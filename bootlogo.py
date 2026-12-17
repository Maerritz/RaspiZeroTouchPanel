# -*- coding: utf-8 -*-
import os
import time

import pygame

WIDTH, HEIGHT = 480, 320
BG_COLOR = (17, 24, 39)
HA_BLUE = (24, 188, 242)
WHITE = (245, 247, 250)
GRAY = (107, 114, 128)


def update_fb(surface, fb_path="/dev/fb1"):
    raw = pygame.image.tostring(surface, "RGB")
    buf = bytearray(WIDTH * HEIGHT * 2)
    idx = 0
    for i in range(0, len(raw), 3):
        r = raw[i] >> 3
        g = raw[i + 1] >> 2
        b = raw[i + 2] >> 3
        rgb565 = (r << 11) | (g << 5) | b
        buf[idx] = rgb565 & 0xFF
        buf[idx + 1] = (rgb565 >> 8) & 0xFF
        idx += 2
    with open(fb_path, "wb") as framebuffer:
        framebuffer.write(buf)


def draw_ha_logo(surface, cx, cy, size):
    half = size // 2
    roof_top = (cx, cy - half)
    roof_left = (cx - half, cy - 5)
    roof_right = (cx + half, cy - 5)
    base_left = (cx - int(half * 0.78), cy - 5)
    base_right = (cx + int(half * 0.78), cy - 5)
    bottom_left = (cx - int(half * 0.78), cy + half)
    bottom_right = (cx + int(half * 0.78), cy + half)

    house_poly = [roof_top, roof_right, base_right, bottom_right,
                  bottom_left, base_left, roof_left]
    pygame.draw.polygon(surface, HA_BLUE, house_poly)
    pygame.draw.lines(surface, HA_BLUE, False, [roof_left, roof_top, roof_right], 6)
    pygame.draw.rect(surface, HA_BLUE,
                     (cx + int(half * 0.35), cy - int(half * 0.65), 12, 22))

    trunk_bottom = (cx, cy + half)
    trunk_mid = (cx, cy + 5)
    branch_left = (cx - 24, cy + 18)
    branch_right = (cx + 24, cy + 18)
    branch_top = (cx, cy - 22)
    pygame.draw.line(surface, BG_COLOR, trunk_bottom, branch_top, 5)
    pygame.draw.line(surface, BG_COLOR, trunk_mid, branch_left, 5)
    pygame.draw.line(surface, BG_COLOR, trunk_mid, branch_right, 5)

    for node in [branch_left, branch_right, branch_top]:
        pygame.draw.circle(surface, BG_COLOR, node, 8)
        pygame.draw.circle(surface, WHITE, node, 4)


def show_bootlogo(fb_path="/dev/fb1", duration=5.0):
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.font.init()
    screen = pygame.Surface((WIDTH, HEIGHT))
    font_title = pygame.font.SysFont("dejavusans", 26, bold=True)
    font_sub = pygame.font.SysFont("dejavusans", 16)
    start_time = time.time()
    try:
        while time.time() - start_time < duration:
            elapsed = time.time() - start_time
            screen.fill(BG_COLOR)
            draw_ha_logo(screen, WIDTH // 2, HEIGHT // 2 - 35, 110)

            title = font_title.render("Home Assistant", True, WHITE)
            screen.blit(title, (WIDTH // 2 - title.get_width() // 2,
                                HEIGHT // 2 + 40))
            dots = "." * (int(elapsed * 3) % 4)
            sub = font_sub.render("Dashboard startet" + dots, True, GRAY)
            screen.blit(sub, (WIDTH // 2 - sub.get_width() // 2,
                              HEIGHT // 2 + 78))

            progress = min(elapsed / duration, 1.0) if duration else 1.0
            bar_width = 240
            bar_x = WIDTH // 2 - bar_width // 2
            bar_y = HEIGHT - 35
            pygame.draw.rect(screen, (31, 41, 55),
                             (bar_x, bar_y, bar_width, 6), border_radius=3)
            pygame.draw.rect(screen, HA_BLUE,
                             (bar_x, bar_y, int(bar_width * progress), 6),
                             border_radius=3)
            update_fb(screen, fb_path)
            time.sleep(0.05)
    finally:
        pygame.quit()
