from PIL import Image, ImageDraw, ImageFont

from InputStatus import InputStatusEnum


STATE_ROWS = (
    (2, (255, 0, 0)),
    (1, (255, 190, 0)),
    (0, (0, 220, 0)),
)
COLUMNS = (("all", "ALL"), ("prem", "PR"), ("colo", "CO"), ("cloud", "EX"))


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

        draw.text((1, 0), "CheckMK", fill=(230, 255, 255), font=self.font)
        if error:
            status = "SETUP" if error == "Checkmk is not configured" else "ERR"
            draw.text((self.canvas_width - 15, 0), status, fill=(255, 0, 0), font=self.font)

        grid_color = (45, 45, 45)
        column_bounds = tuple(
            (index * self.canvas_width // 4, (index + 1) * self.canvas_width // 4 - 1)
            for index in range(4)
        )
        for x in (self.canvas_width // 4 - 1, self.canvas_width // 2 - 1, 3 * self.canvas_width // 4 - 1):
            draw.line((x, 6, x, self.canvas_height - 1), fill=grid_color)
        for y in (6, 13, 19, 25):
            draw.line((0, y, self.canvas_width - 1, y), fill=grid_color)

        for (column, label), (left, right) in zip(COLUMNS, column_bounds):
            self._draw_centered(draw, label, left, right, 7, (230, 255, 255))

        for y, (state, color) in zip((14, 20, 26), STATE_ROWS):
            for (column, _), (left, right) in zip(COLUMNS, column_bounds):
                value = str(counts.get(state, {}).get(column, 0))
                self._draw_centered(draw, value, left, right, y, color)

        if not isHorizontal:
            frame = frame.rotate(90, expand=True)
        return frame

    def _draw_centered(self, draw, text, left, right, y, color):
        width = self.font.getmask(text).getbbox()[2]
        x = left + (right - left + 1 - width) // 2
        draw.text((x, y), text, fill=color, font=self.font)
