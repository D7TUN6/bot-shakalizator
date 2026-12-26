import asyncio
import json
import logging
from pathlib import Path

from src.config import clamp, level_to_t, lerp
from src.effects import (
    compile_hifi_filter,
    gamut_vf,
    glitch_image_vf,
    photo_gamut,
    raw_denoise_filter,
    raw_wb_filter,
)
from src.media.shared import (
    DTUNIZER_PALETTE,
    pixelate_filter,
    run_ffmpeg,
    run_ffprobe,
    TempWorkspace,
)
from src.media.sstv import process_sstv_photo

logger = logging.getLogger(__name__)

RAW_EXTENSIONS = [
    "dng", "raw", "cr2", "cr3", "nef", "arw", "rw2", "orf", "raf", "pef",
    "erf", "srw", "3fr", "kdc", "dcr", "srw",
]

HIFI_LITE_MAX_SIDE = 1280
HIFI_LITE_Q = 4
PHOTO_CHEW_MAX_SIDE = 1280
PHOTO_CHEW_Q = 20
ANALYZE_MAX_SIDE = 1024


def _fit_filter(limit):
    return (
        f"scale='min(iw,{limit})':'min(ih,{limit})':"
        "force_original_aspect_ratio=decrease:flags=lanczos"
    )


class ImageStats:
    def __init__(self, yavg=0.0, satavg=0.0, satmax=0.0, brng=0.0, noise_est=0.0):
        self.yavg = yavg
        self.satavg = satavg
        self.satmax = satmax
        self.brng = brng
        self.noise_est = noise_est


def escape_lavfi_path(path):
    raw = str(path).replace("'", "").replace("\\", "")
    return f"'{raw}'"


async def _lavfi_tags(graph, tags):
    args = [
        "-v", "error",
        "-f", "lavfi",
        "-i", graph,
        "-show_entries", f"frame_tags={','.join(tags)}",
        "-of", "json",
    ]
    stdout = await run_ffprobe(args)
    parsed = json.loads(stdout.decode("utf-8", errors="replace"))

    out = [0.0] * len(tags)
    frames = parsed.get("frames", [])
    for frame in frames:
        tagmap = frame.get("tags", {})
        for i, tag in enumerate(tags):
            if tag in tagmap:
                try:
                    out[i] = float(tagmap[tag])
                except (ValueError, TypeError):
                    pass
    return out


async def _lavfi_tag(graph, tag):
    v = await _lavfi_tags(graph, [tag])
    return v[0]


async def analyze_image(path):
    p = escape_lavfi_path(path)
    fit = _fit_filter(ANALYZE_MAX_SIDE)
    main_graph = f"movie={p},{fit},format=rgb24,signalstats"
    noise_graph = (
        f"movie={p},{fit},format=rgb24,split[a][b];"
        f"[a]gblur=sigma=3[blur];"
        f"[b][blur]blend=all_mode=difference,format=gray,signalstats"
    )

    main, noise = await asyncio.gather(
        _lavfi_tags(
            main_graph,
            [
                "lavfi.signalstats.YAVG",
                "lavfi.signalstats.SATAVG",
                "lavfi.signalstats.SATMAX",
                "lavfi.signalstats.YMAX",
                "lavfi.signalstats.YMIN",
            ],
        ),
        _lavfi_tag(noise_graph, "lavfi.signalstats.YAVG"),
    )

    yavg = main[0]
    satavg = main[1]
    satmax = main[2]
    brng = max(main[3] - main[4], 0.0)

    logger.debug(
        "analyze_image %s yavg=%s satavg=%s satmax=%s brng=%s noise=%s",
        path, yavg, satavg, satmax, brng, noise,
    )

    return ImageStats(yavg=yavg, satavg=satavg, satmax=satmax, brng=brng, noise_est=noise)


async def _measure_channel_means(path):
    p = escape_lavfi_path(path)
    base = f"movie={p},{_fit_filter(ANALYZE_MAX_SIDE)},format=rgb24,"

    red = await _lavfi_tag(
        f"{base}geq=r='r(X,Y)':g='r(X,Y)':b='r(X,Y)',format=gray,signalstats",
        "lavfi.signalstats.YAVG",
    )
    green = await _lavfi_tag(
        f"{base}geq=r='g(X,Y)':g='g(X,Y)':b='g(X,Y)',format=gray,signalstats",
        "lavfi.signalstats.YAVG",
    )
    blue = await _lavfi_tag(
        f"{base}geq=r='b(X,Y)':g='b(X,Y)':b='b(X,Y)',format=gray,signalstats",
        "lavfi.signalstats.YAVG",
    )

    return (red, green, blue)


def is_raw_photo(path):
    ext = Path(path).suffix.lstrip(".").lower()
    return ext in RAW_EXTENSIONS


async def _demosaic_ffmpeg(src, out):
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-frames:v", "1",
        "-pix_fmt", "rgb24",
        str(out),
    ]
    await run_ffmpeg(cmd)


async def _demosaic_dcraw(src):
    out = src.with_suffix(".tiff")
    proc = await asyncio.create_subprocess_exec(
        "dcraw", "-T", "-o", "1", "-q", "3", "-w", str(src),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    await proc.wait()
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError("dcraw failed to convert raw file")
    return out


async def _demosaic_raw(src, workspace):
    if not is_raw_photo(src):
        return (src, "ffmpeg")

    inter = workspace.file("inter.png")

    try:
        p = await _demosaic_dcraw(src)
        return (p, "dcraw")
    except Exception as e:
        logger.warning("dcraw failed (%s), trying ffmpeg demosaic", e)
        await _demosaic_ffmpeg(src, inter)
        return (inter, "ffmpeg")


def _build_manual_hifi_filter(params):
    vf = []
    vf.append(
        f"eq=gamma={clamp(params.gamma, 0.5, 2.0):.2f}:"
        f"contrast={clamp(params.contrast, 0.5, 2.0):.2f}:"
        f"saturation={clamp(params.saturation, 0.5, 2.5):.2f}"
    )
    if params.denoise > 0.0:
        d = params.denoise
        if d >= 3.0:
            vf.append(f"nlmeans=1.0:{d * 0.5:.2f}:20:7:5")
        else:
            vf.append(f"hqdn3d={d:.1f}:{d:.1f}:4:3")
    if params.sharpness > 0.0:
        vf.append(
            f"unsharp=5:5:{clamp(params.sharpness, 0.0, 2.0):.2f}:5:5:0.0"
        )
    return ",".join(vf)


def _build_photo_vf(data, stats, wb, is_raw):
    hifi_on = not data.hifi.is_off()
    lite = data.hifi.is_lite()
    enhancing = data.hifi.is_enhancing()
    vf = []
    if hifi_on and is_raw:
        if wb is not None:
            r, g, b = wb
            vf.append(raw_wb_filter(r, g, b))
        if enhancing:
            vf.append(raw_denoise_filter())
    enh = None
    if data.hifi.is_manual():
        p = data.hifi.manual_params()
        enh = _build_manual_hifi_filter(p)
    elif enhancing:
        enh = compile_hifi_filter(data.hifi, stats)
    if enh:
        vf.append(enh)
    if not hifi_on or lite:
        if data.pix:
            vf.append(pixelate_filter(data.pix_deg))
        if data.dist:
            scope = data.dist_scope
            if scope in ("video", "both"):
                vf.append(gamut_vf(data.dist_video))
    if getattr(data, "glitch", False):
        vf.append(glitch_image_vf())
    return vf


async def _video_size(path):
    out = await run_ffprobe([
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "csv=p=0",
        str(path),
    ])
    s = out.decode("utf-8", errors="replace").strip()
    parts = s.split(",")
    if len(parts) < 2:
        raise RuntimeError("cannot parse video dimensions")
    return (int(parts[0].strip()), int(parts[1].strip()))


async def _chew_photo(path, workspace):
    tmp = workspace.file("chew.jpg")
    cmd = [
        "ffmpeg", "-y",
        "-i", str(path),
        "-vf", _fit_filter(PHOTO_CHEW_MAX_SIDE),
        "-frames:v", "1",
        "-q:v", str(PHOTO_CHEW_Q),
        str(tmp),
    ]
    await run_ffmpeg(cmd)
    tmp.replace(path)


async def process_photo(src, data, out):
    level = data.level
    t = level_to_t(level)
    if getattr(data, "qscale", None) is not None:
        qv = int(clamp(float(data.qscale), 1.0, 31.0))
    elif data.hifi.is_lite():
        qv = HIFI_LITE_Q
    else:
        qv = int(clamp(lerp(2.0, 31.0, t), 2.0, 31.0))

    src = Path(src)
    out = Path(out)
    req_dir = Path(data.req_dir)
    ws = TempWorkspace(req_dir)

    is_raw = is_raw_photo(src)
    input_path = src
    wb_source = None
    demosaiced = False

    if is_raw:
        inter, source = await _demosaic_raw(src, ws)
        input_path = inter
        wb_source = source
        demosaiced = True

    stats = None
    if data.hifi.mode == "auto":
        stats = await analyze_image(input_path)

    wb = None
    if demosaiced and wb_source == "ffmpeg":
        r, g, b = await _measure_channel_means(input_path)
        wb = (r, g, b)

    vf = _build_photo_vf(data, stats, wb, is_raw)
    if getattr(data, "scale_w", None) is not None:
        scale_h = data.scale_h if getattr(data, "scale_h", None) is not None else -2
        vf.insert(0, f"scale={int(data.scale_w)}:{scale_h}")
    elif data.hifi.is_lite():
        vf.insert(0, _fit_filter(HIFI_LITE_MAX_SIDE))

    n_passes = (4 * max(level, 1)) if data.hifi.is_off() else 1
    if getattr(data, "qscale", None) is not None:
        n_passes = 1
    elif not data.hifi.is_lite():
        n_passes = max(4, min(n_passes, 64))

    work_factor = (
        lerp(1.0, 0.5, clamp(t, 0.0, 1.0))
        if data.hifi.is_off() and getattr(data, "qscale", None) is None
        else 1.0
    )

    restore_w = None
    restore_h = None
    if work_factor < 0.999:
        restore_w, restore_h = await _video_size(input_path)

    current = input_path
    for i in range(n_passes):
        is_last = i + 1 == n_passes
        pv = qv if i == 0 else 31
        vfstr = ",".join(vf) if i == 0 else ""
        if i == 0 and work_factor < 0.999:
            sf = f"scale=iw*{work_factor:.4f}:ih*{work_factor:.4f}"
            vfstr = f"{sf},{vfstr}" if vfstr else sf

        next_path = out if is_last else ws.file(f"pass{i + 1}.jpg")

        final_vf = None
        if is_last and work_factor < 0.999 and restore_w and restore_h:
            final_vf = f"scale={restore_w}:{restore_h}:flags=neighbor"

        cmd = ["ffmpeg", "-y", "-i", str(current)]

        combined_vf = vfstr
        if final_vf:
            combined_vf = f"{vfstr},{final_vf}" if vfstr else final_vf
        if combined_vf:
            cmd.extend(["-vf", combined_vf])

        cmd.extend(["-q:v", str(pv), str(next_path)])
        logger.debug("photo pass%d cmd: %s", i + 1, " ".join(cmd))
        await run_ffmpeg(cmd)
        current = next_path

    if getattr(data, "chew", False):
        await _chew_photo(out, ws)

    if getattr(data, "dtunizer", False):
        await _dtunizer_photo(out, ws)

    if getattr(data, "sstv", False) or getattr(data, "sstv_arthouse", False):
        await process_sstv_photo(
            out,
            out,
            bool(getattr(data, "sstv_arthouse", False)),
        )


async def _dtunizer_photo(path, workspace):
    palette = DTUNIZER_PALETTE
    if not palette.is_file():
        palette = workspace.file("palette.png")
        await run_ffmpeg(
            [
                "ffmpeg", "-y",
                "-i", str(path),
                "-vf", "palettegen=max_colors=256",
                str(palette),
            ]
        )
    tmp = workspace.file("dtunized.jpg")
    await run_ffmpeg(
        [
            "ffmpeg", "-y",
            "-i", str(path),
            "-i", str(palette),
            "-filter_complex", "paletteuse",
            "-frames:v", "1",
            "-q:v", "2",
            str(tmp),
        ]
    )
    tmp.replace(path)


async def dumbphone_photo(src, out, data):
    from PIL import Image

    src = Path(src)
    out = Path(out)

    img = Image.open(src)

    if data.pix:
        deg = max(2, data.pix_deg)
        ow, oh = img.size
        sw = max(1, ow // deg)
        sh = max(1, oh // deg)
        small = img.resize((sw, sh), Image.NEAREST)
        img = small.resize((ow, oh), Image.NEAREST)

    if data.dist:
        img = photo_gamut(img, data.dist_video)

    rgb = img.convert("RGB")
    w, h = rgb.size
    if w > h:
        target_w, target_h = 220, 176
    else:
        target_w, target_h = 176, 220

    ratio = min(target_w / w, target_h / h)
    new_w = int(w * ratio)
    new_h = int(h * ratio)

    resized = rgb.resize((new_w, new_h), Image.LANCZOS)
    canvas = Image.new("RGB", (target_w, target_h))
    paste_x = (target_w - new_w) // 2
    paste_y = (target_h - new_h) // 2
    canvas.paste(resized, (paste_x, paste_y))

    canvas.save(out, "JPEG", quality=35)


async def lobit_photo(src, out, data):
    from PIL import Image

    src = Path(src)
    out = Path(out)

    img = Image.open(src)

    if data.pix:
        deg = max(2, data.pix_deg)
        ow, oh = img.size
        sw = max(1, ow // deg)
        sh = max(1, oh // deg)
        small = img.resize((sw, sh), Image.NEAREST)
        img = small.resize((ow, oh), Image.NEAREST)

    if data.dist:
        img = photo_gamut(img, data.dist_video)

    rgb = img.convert("RGB")
    resized = rgb.resize((128, 96), Image.NEAREST)

    resized.save(out, "JPEG", quality=5)
