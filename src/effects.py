from src.config import clamp

AUTO_DENOISE_THRESHOLD = 8.0

HIFI_PARAMS = [
    ("gamma", 0.05, 0.5, 2.0),
    ("contrast", 0.05, 0.5, 2.0),
    ("saturation", 0.05, 0.5, 2.5),
    ("sharpness", 0.1, 0.0, 2.0),
    ("denoise", 0.5, 0.0, 6.0),
]


class HiFiManualParams:
    def __init__(self, gamma=1.0, contrast=1.0, saturation=1.2, sharpness=0.8, denoise=0.0):
        self.gamma = gamma
        self.contrast = contrast
        self.saturation = saturation
        self.sharpness = sharpness
        self.denoise = denoise


class HiFiEffect:
    def __init__(self, mode="off", params=None):
        self.mode = mode
        self.params = params or HiFiManualParams()

    @staticmethod
    def from_mode(mode, params=None):
        return HiFiEffect(mode, params or HiFiManualParams())

    def is_off(self):
        return self.mode == "off"

    def is_manual(self):
        return self.mode == "manual"

    def is_lite(self):
        return self.mode == "lite"

    def is_enhancing(self):
        return self.mode in ("auto", "manual")

    def manual_params(self):
        if self.mode == "manual":
            return HiFiManualParams(
                self.params.gamma,
                self.params.contrast,
                self.params.saturation,
                self.params.sharpness,
                self.params.denoise,
            )
        return HiFiManualParams()

    def manual_param(self, param):
        if self.mode == "manual":
            return getattr(self.params, param, 0.0)
        return 0.0

    def with_manual_param(self, param, value):
        p = self.manual_params()
        setattr(p, param, value)
        return HiFiEffect("manual", p)

    def step_manual_param(self, param, direction):
        for k, step, lo, hi in HIFI_PARAMS:
            if k == param:
                cur = self.manual_param(param)
                nxt = clamp(cur + step * direction, lo, hi)
                return self.with_manual_param(param, nxt)
        return self


def bass_vf(deg):
    d = max(0.1, deg)
    g1 = clamp(28.0 * d, 0.0, 30.0)
    g2 = clamp(22.0 * d, 0.0, 28.0)
    g3 = clamp(14.0 * d, 0.0, 20.0)
    g4 = clamp(8.0 * d, 0.0, 14.0)
    return (
        f"equalizer=f=60:width_type=o:width=2:g={g1:.1f},"
        f"equalizer=f=150:width_type=o:width=2:g={g2:.1f},"
        f"equalizer=f=350:width_type=o:width=2:g={g3:.1f},"
        f"equalizer=f=700:width_type=o:width=3:g={g4:.1f}"
    )


def dist_audio_vf(amount):
    a = max(0.1, amount)
    drive = clamp(a * 5.0, 2.0, 30.0)
    return f"volume={drive:.1f},aeval='tanh(val(0)*3)':c=same"


def gamut_vf(amount):
    a = max(0.0, amount)
    bright = clamp(a * 0.4, 0.0, 0.8)
    contrast = clamp(1.0 + a * 4.0, 1.0, 12.0)
    sat = clamp(1.0 + a * 3.0, 1.0, 8.0)
    return f"eq=brightness={bright:.2f}:contrast={contrast:.2f}:saturation={sat:.2f}"


def photo_gamut(img, amount):
    from PIL import Image
    import numpy as np

    a = max(0.0, amount)
    rgb = np.array(img.convert("RGB"), dtype=np.float64)

    r = rgb[:, :, 0]
    g = rgb[:, :, 1]
    b = rgb[:, :, 2]

    max_c = np.maximum(np.maximum(r, g), b)
    min_c = np.minimum(np.minimum(r, g), b)
    delta = max_c - min_c

    saturation = np.divide(delta, max_c, out=np.zeros_like(delta), where=max_c != 0)
    value = max_c

    sat_mult = clamp(a * 3.0, 0.0, 8.0)
    saturation = np.minimum(saturation * (1.0 + sat_mult), 1.0)

    new_max = value
    new_min = new_max * (1.0 - saturation)

    ratio = np.divide(
        new_max - new_min, delta, out=np.zeros_like(delta), where=delta != 0
    )

    out_r = np.minimum(new_min + (r - min_c) * ratio, 255.0)
    out_g = np.minimum(new_min + (g - min_c) * ratio, 255.0)
    out_b = np.minimum(new_min + (b - min_c) * ratio, 255.0)

    result = np.stack([out_r, out_g, out_b], axis=-1).clip(0, 255).astype(np.uint8)
    return Image.fromarray(result, "RGB")


def raw_wb_filter(red_mean, green_mean, blue_mean):
    max_mean = max(red_mean, green_mean, blue_mean, 1.0)
    rr = clamp(max_mean / max(red_mean, 1.0), 0.2, 2.0)
    gg = clamp(max_mean / max(green_mean, 1.0), 0.2, 2.0)
    bb = clamp(max_mean / max(blue_mean, 1.0), 0.2, 2.0)
    return f"colorchannelmixer=rr={rr:.3f}:gg={gg:.3f}:bb={bb:.3f}"


def raw_denoise_filter():
    return "hqdn3d=3:2:4:3"


def glitch_image_vf():
    return "rgbashift=rh=-8:bh=8:rv=4:bv=-4,noise=alls=45:allf=t+u"


def glitch_video_bsf(codec_key, wrap_mp4=False):
    if codec_key in ("h264", "utvideo", "wmv1"):
        return "noise=amount=if(key\\,0\\,1500)"
    if wrap_mp4:
        return "noise=amount=if(key\\,0\\,2000)"
    return "noise=amount=2000"


def compile_hifi_filter(effect, stats=None):
    if effect.is_off():
        return None

    if effect.mode == "auto":
        if stats is None:
            return None
        vf = []
        if stats.yavg < 90.0:
            vf.append("eq=gamma=1.15:contrast=1.1")
        if stats.satavg < 40.0:
            vf.append("eq=saturation=1.35")
        if stats.noise_est > AUTO_DENOISE_THRESHOLD:
            vf.append(raw_denoise_filter())
        vf.append("unsharp=5:5:0.8:5:5:0.0")
        if not vf:
            return None
        return ",".join(vf)

    if effect.mode == "manual":
        p = effect.params
        vf = []
        vf.append(
            f"eq=gamma={clamp(p.gamma, 0.5, 2.0):.2f}:"
            f"contrast={clamp(p.contrast, 0.5, 2.0):.2f}:"
            f"saturation={clamp(p.saturation, 0.5, 2.5):.2f}"
        )
        d = p.denoise
        if d > 0.0:
            if d >= 3.0:
                vf.append(f"nlmeans=1.0:{d * 0.5:.2f}:20:7:5")
            else:
                vf.append(f"hqdn3d={d:.1f}:{d:.1f}:4:3")
        s = p.sharpness
        if s > 0.0:
            vf.append(f"unsharp=5:5:{clamp(s, 0.0, 2.0):.2f}:5:5:0.0")
        return ",".join(vf)

    return None
