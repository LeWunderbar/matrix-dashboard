from PIL import Image, ImageDraw, ImageFont

from InputStatus import InputStatusEnum


STATE_ROWS = (
    (2, "CRIT", (255, 0, 0)),
    (1, "WARN", (255, 190, 0)),
    (0, "OK", (0, 220, 0)),
)
LOCATIONS = (("cloud", "CLOUD"), ("prem", "PREM"), ("colo", "COLO"))


class CheckmkScreen:
    def __init__(self, config, modules, default_actions):
        self.modules = modules
        self.default_actions = default_actions
        self.canvas_width = config.getint("System", "canvas_width", fallback=64)
        self.canvas_height = config.getint("System", "canvas_height", fallback=32)
        self.font = ImageFont.truetype("fonts/tiny.otf", 5)

    def generate(self, isHorizontal, inputStatus):
        if inputStatus is InputStatusEnum.SINGLE_PRESS:
            self.default_actions["toggle_display"]()
        elif inputStatus is InputStatusEnum.ENCODER_INCREASE:
            self.default_actions["switch_next_app"]()
        elif inputStatus is InputStatusEnum.ENCODER_DECREASE:
            self.default_actions["switch_prev_app"]()

        frame = Image.new("RGB", (self.canvas_width, self.canvas_height), (0, 0, 0))
        draw = ImageDraw.Draw(frame)
        counts, error = self.modules["checkmk"].get_snapshot()

        draw.text((1, 0), "CHECKMK", fill=(230, 255, 255), font=self.font)
        if error:
            status = "SETUP" if error == "Checkmk is not configured" else "ERR"
            draw.text((self.canvas_width - 15, 0), status, fill=(255, 0, 0), font=self.font)

        grid_color = (45, 45, 45)
        for x in (17, 33, 49):
            draw.line((x, 6, x, self.canvas_height - 1), fill=grid_color)
        for y in (6, 13, 19, 25):
            draw.line((0, y, self.canvas_width - 1, y), fill=grid_color)

        column_bounds = ((18, 32), (34, 48), (50, self.canvas_width - 1))
        for (location, label), (left, right) in zip(LOCATIONS, column_bounds):
            self._draw_centered(draw, label, left, right, 7, (230, 255, 255))

        for y, (state, label, color) in zip((14, 20, 26), STATE_ROWS):
            draw.text((1, y), label, fill=color, font=self.font)
            for (location, _), (left, right) in zip(LOCATIONS, column_bounds):
                value = str(counts.get(state, {}).get(location, 0))
                self._draw_centered(draw, value, left, right, y, color)

        if not isHorizontal:
            frame = frame.rotate(90, expand=True)
        return frame

    def _draw_centered(self, draw, text, left, right, y, color):
        width = self.font.getmask(text).getbbox()[2]
        x = left + (right - left + 1 - width) // 2
        draw.text((x, y), text, fill=color, font=self.font)
