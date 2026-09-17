import asyncio
import logging
from pathlib import Path

from src.config import FFMPEG_LIMIT, FFMPEG_TIMEOUT
from src.effects import bass_vf, dist_audio_vf, gamut_vf
from src.ramfs import TempFile

logger = logging.getLogger(__name__)

_FFMPEG_SEM = asyncio.Semaphore(min(FFMPEG_LIMIT, 2))


async def run_ffmpeg(cmd):
    async with _FFMPEG_SEM:
        full_cmd = list(cmd)
        if full_cmd and full_cmd[0] in ("ffmpeg", "ffprobe"):
            full_cmd = [full_cmd[0], "-protocol_whitelist", "file"] + full_cmd[1:]

        logger.debug("ffmpeg cmd: %s", " ".join(full_cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *full_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=FFMPEG_TIMEOUT
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                raise RuntimeError(f"ffmpeg timed out after {FFMPEG_TIMEOUT}s")

            if proc.returncode != 0:
                err = stderr.decode("utf-8", errors="replace")
                logger.error(
                    "ffmpeg failed (rc=%d)\ncmd: %s\nstderr: %s",
                    proc.returncode,
                    " ".join(full_cmd),
                    err,
                )
                raise RuntimeError(f"ffmpeg exited with code {proc.returncode}")

            return stdout
        except FileNotFoundError:
            raise RuntimeError(f"failed to spawn {full_cmd[0]}")


async def run_ffprobe(args):
    full = ["ffprobe"] + list(args)
    return await run_ffmpeg(full)


def build_audio_filters(data, sample_rate, level):
    af = []
    if data.bass:
        af.append(bass_vf(data.bass_deg))
    if level >= 7:
        af.append("acrusher=level_in=2:level_out=0.5:mode=log:bits=8:aa=0.5")
    af.append(f"aresample={sample_rate}")
    af.append("aformat=channel_layouts=mono")
    if data.dist:
        scope = data.dist_scope
        if scope in ("audio", "both"):
            af.append(dist_audio_vf(data.dist_audio))
    return af


def pixelate_filter(deg, res_w=None, res_h=None):
    d = max(2, deg)
    if res_w is not None and res_h is not None:
        return f"scale='iw/{d}':'ih/{d}':flags=neighbor,scale={res_w}:{res_h}:flags=neighbor"
    return f"scale=iw/{d}:ih/{d}:flags=neighbor,scale=iw*{d}:ih*{d}:flags=neighbor"


def video_soft_filters(data, res_w=None, res_h=None):
    soft = []
    if data.pix:
        soft.append(pixelate_filter(data.pix_deg, res_w, res_h))
    if data.dist:
        scope = data.dist_scope
        if scope in ("video", "both"):
            soft.append(gamut_vf(data.dist_video))
    return soft


class TempWorkspace:
    def __init__(self, base):
        self._guard = []
        self._base = base

    def track(self, path):
        self._guard.append(TempFile(Path(path)))

    def file(self, base, name):
        p = Path(base) / name
        self.track(p)
        return p
