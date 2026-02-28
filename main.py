"""
DESCEND

FILES (same folder as this script):
- background.webp   (required)
- music.mp3         (optional: loops once gameplay begins)
- golem.png         (optional)

Flow:
Start Screen -> Instructions Screen -> Level Card -> Gameplay

Controls:
- Move: A/D or Left/Right
- Jump: Space or Up (normal jump)
- Superjump: W (2x jump height, costs 1 Drill Power)
- Drill-through: Hold S / Down while landing on a platform (costs 1 Drill Power + 5s core energy)
- R: Reset run to Level 0 (skips start + instructions)
- Esc: Quit
"""

import math
import random
import sys
from dataclasses import dataclass

import pygame

# ----------------------------
# Core tuning
# ----------------------------
FPS = 60

GRAVITY = 2200.0
MOVE_SPEED = 340.0
JUMP_VEL = 760.0
MAX_FALL = 1500.0

ROOM_STAGES = 20
STAGE_HEIGHT = 520
ROOM_HEIGHT = ROOM_STAGES * STAGE_HEIGHT

TIMER_START = 60.0
SHARD_BONUS = 4.0

# Drills are a shared resource: drill-through + superjump
DRILL_START = 1
DRILL_PICKUP = 1
NUM_DRILL_PICKUPS_PER_LEVEL = 5
DRILL_DAMAGE_SECONDS = 5.0

KEYS_REQUIRED = 3
NUM_KEYS_PER_LEVEL = 3
NUM_SHARDS_PER_LEVEL = 24

PLAT_W_MIN = 160
PLAT_W_MAX = 320
PLAT_H = 18
PLAT_PER_STAGE_MIN = 3
PLAT_PER_STAGE_MAX = 5

# Bounce: start 1100, +100/level
BOUNCE_BASE = 1100.0
BOUNCE_PER_LEVEL = 100.0
BOUNCE_MAX = 2600.0

LEVEL_CARD_TIME = 1.0

# --- HITBOX (stable) ---
HITBOX_W = 34
HITBOX_H = 54

# --- Sprite (overlay) ---
SPRITE_TARGET_H = 110
SPRITE_FEET_Y_OFFSET = -8  # visual: move sprite slightly up so feet sit nicer

# Core dot placement (moved up)
CORE_OFFSET_X = -6
CORE_FACTOR_Y = 0.50

# Background tuning
BG_DIM_ALPHA = 70
BG_BLUR_SCALE = 0.18

# Music
MUSIC_FILE = "music.mp3"
MUSIC_VOLUME = 0.55

# Colors
BG = (14, 16, 24)
FG = (220, 225, 240)

SOLID = (70, 76, 92)

# Bouncy platforms: bright red
BOUNCY = (240, 60, 60)
BOUNCY_HINT = (255, 180, 180)

KEY_COLOR = (255, 220, 90)
SHARD_COLOR = (100, 220, 255)
DRILL_COLOR = (255, 120, 120)

DOOR_COLOR = (40, 160, 120)
WHITE = (255, 255, 255)


# ----------------------------
# Helpers
# ----------------------------
def clamp(x, a, b):
    return max(a, min(b, x))


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_color(c1, c2, t):
    return (
        int(lerp(c1[0], c2[0], t)),
        int(lerp(c1[1], c2[1], t)),
        int(lerp(c1[2], c2[2], t)),
    )


def time_to_color(frac_remaining: float):
    """Green -> Yellow -> Orange -> Red as time runs out."""
    frac_remaining = clamp(frac_remaining, 0.0, 1.0)
    green = (60, 220, 120)
    yellow = (240, 220, 80)
    orange = (255, 150, 60)
    red = (255, 70, 70)

    if frac_remaining >= 0.66:
        t = (frac_remaining - 0.66) / 0.34
        return lerp_color(yellow, green, t)
    elif frac_remaining >= 0.33:
        t = (frac_remaining - 0.33) / 0.33
        return lerp_color(orange, yellow, t)
    else:
        t = frac_remaining / 0.33
        return lerp_color(red, orange, t)


def ease_out(t: float) -> float:
    t = clamp(t, 0.0, 1.0)
    return 1.0 - (1.0 - t) ** 3


def get_font(size: int, bold: bool = False):
    candidates = ["Orbitron", "Audiowide", "Rajdhani", "Oxanium", "Exo 2", "Bahnschrift", "Segoe UI", "Consolas"]
    for name in candidates:
        path = pygame.font.match_font(name, bold=bold)
        if path:
            return pygame.font.Font(path, size)
    return pygame.font.Font(None, size)


def blit_rotate_about_pivot(screen, image, angle_deg, pivot_screen_xy, pivot_in_image_xy):
    """
    Rotate image around a specific pivot point (pivot_in_image_xy),
    and place that pivot at pivot_screen_xy. This prevents jitter caused by bbox drift.
    """
    pivot = pygame.math.Vector2(pivot_in_image_xy)
    pivot_screen = pygame.math.Vector2(pivot_screen_xy)

    # rotate the image
    rotated = pygame.transform.rotozoom(image, angle_deg, 1.0)

    # offset from pivot to top-left in original
    w, h = image.get_size()
    # vector from pivot to image center
    image_center = pygame.math.Vector2(w / 2, h / 2)
    pivot_to_center = image_center - pivot

    # rotate that vector
    rotated_pivot_to_center = pivot_to_center.rotate(-angle_deg)

    # now rotated image center should be at:
    rotated_center = pivot_screen + rotated_pivot_to_center

    rect = rotated.get_rect(center=(int(round(rotated_center.x)), int(round(rotated_center.y))))
    screen.blit(rotated, rect.topleft)


# ----------------------------
# World objects
# ----------------------------
@dataclass
class Platform:
    rect: pygame.Rect
    kind: str  # "solid" or "bouncy"


@dataclass
class Pickup:
    rect: pygame.Rect
    kind: str  # "key" | "shard" | "drill"
    taken: bool = False


# ----------------------------
# Game
# ----------------------------
class Game:
    def __init__(self):
        pygame.init()
        pygame.display.set_caption("Descend")

        self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        self.W, self.H = self.screen.get_size()
        self.clock = pygame.time.Clock()

        self.font = get_font(18)
        self.font_small = get_font(16)
        self.mid = get_font(28, bold=True)
        self.big = get_font(64, bold=True)
        self.huge = get_font(84, bold=True)

        # Time bar top-right
        self.BAR_W, self.BAR_H = 320, 16
        self.BAR_MARGIN = 18
        self.BAR_X = self.W - self.BAR_MARGIN - self.BAR_W
        self.BAR_Y = 14

        # Optional sprite
        self.sprite_raw = None
        self.sprite_scaled = None
        try:
            self.sprite_raw = pygame.image.load("golem.png").convert_alpha()
        except Exception:
            self.sprite_raw = None

        if self.sprite_raw is not None:
            scale = SPRITE_TARGET_H / self.sprite_raw.get_height()
            w = max(1, int(self.sprite_raw.get_width() * scale))
            h = max(1, int(self.sprite_raw.get_height() * scale))
            self.sprite_scaled = pygame.transform.smoothscale(self.sprite_raw, (w, h))

        # Background
        self.bg_blurred = None
        self._load_background()

        # Music
        self.music_ready = False
        self.music_started = False
        self._init_music()

        # Animation state
        self.facing = 1  # +1 = unflipped, -1 = flipped
        self.step_phase = 0.0
        self.land_squash_t = 0.0
        self.bounce_stretch_t = 0.0

        self.restart_to_start()

    # ---------- music ----------
    def _init_music(self):
        try:
            pygame.mixer.init()
            pygame.mixer.music.load(MUSIC_FILE)
            pygame.mixer.music.set_volume(MUSIC_VOLUME)
            self.music_ready = True
        except Exception:
            self.music_ready = False

    def start_music_if_needed(self):
        if self.music_ready and (not self.music_started):
            try:
                pygame.mixer.music.play(-1)
                self.music_started = True
            except Exception:
                pass

    # ---------- background ----------
    def _load_background(self):
        try:
            raw = pygame.image.load("background.webp").convert()
        except Exception:
            raw = None

        if raw is None:
            self.bg_blurred = None
            return

        scaled = pygame.transform.smoothscale(raw, (self.W, self.H))
        sw = max(1, int(self.W * BG_BLUR_SCALE))
        sh = max(1, int(self.H * BG_BLUR_SCALE))
        small = pygame.transform.smoothscale(scaled, (sw, sh))
        self.bg_blurred = pygame.transform.smoothscale(small, (self.W, self.H))

    def draw_background(self):
        if self.bg_blurred is None:
            self.screen.fill(BG)
            return

        self.screen.blit(self.bg_blurred, (0, 0))
        overlay = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, BG_DIM_ALPHA))
        self.screen.blit(overlay, (0, 0))

    def draw_text_center(self, font, text, y, color=WHITE, shadow=True):
        if shadow:
            s1 = font.render(text, True, (0, 0, 0))
            s1.set_alpha(120)
            self.screen.blit(s1, (self.W // 2 - s1.get_width() // 2 + 3, y + 3))
        s2 = font.render(text, True, color)
        self.screen.blit(s2, (self.W // 2 - s2.get_width() // 2, y))

    # ---------- resets ----------
    def restart_to_start(self):
        self.base_seed = random.randint(1, 10**9)

        self.state = "start"
        self.level_card_t = 0.0

        self.timer_max = TIMER_START
        self.timer = TIMER_START
        self.drills = DRILL_START

        self.level_index = 0
        self.keys = 0
        self.jump_intent = None

        self.platforms = []
        self.pickups = []
        self.door_rect = pygame.Rect(0, 0, 0, 0)

        self.px = self.W * 0.5
        self.py = 90.0
        self.vx = 0.0
        self.vy = 0.0
        self.can_jump = False

        self.camera_y = 0.0

        self.facing = 1
        self.step_phase = 0.0
        self.land_squash_t = 0.0
        self.bounce_stretch_t = 0.0

        self.build_level(0)

    def restart_to_level0(self):
        self.base_seed = random.randint(1, 10**9)
        self.timer_max = TIMER_START
        self.timer = TIMER_START
        self.drills = DRILL_START
        self.jump_intent = None
        self.build_level(0)
        self.enter_level_card()

    # ---------- level generation ----------
    def rng_for_level(self, level_index: int) -> random.Random:
        seed = (self.base_seed + level_index * 99991) & 0xFFFFFFFF
        return random.Random(seed)

    def bounce_strength(self) -> float:
        return min(BOUNCE_MAX, BOUNCE_BASE + self.level_index * BOUNCE_PER_LEVEL)

    def build_level(self, level_index: int):
        self.level_index = level_index
        self.level_start_y = level_index * ROOM_HEIGHT
        self.keys = 0

        rng = self.rng_for_level(level_index)
        bouncy_prob = clamp(0.40 + 0.08 * level_index, 0.40, 0.92)

        self.platforms = []
        self.pickups = []

        self.px = self.W * 0.5
        self.py = self.level_start_y + 90.0
        self.vx = 0.0
        self.vy = 0.0
        self.can_jump = False

        start = pygame.Rect(self.W // 2 - 180, int(self.level_start_y + 120), 360, PLAT_H)
        self.platforms.append(Platform(start, "solid"))

        for stage in range(ROOM_STAGES):
            top_y = self.level_start_y + stage * STAGE_HEIGHT + 220
            count = rng.randint(PLAT_PER_STAGE_MIN, PLAT_PER_STAGE_MAX)
            for _ in range(count):
                w = rng.randint(PLAT_W_MIN, PLAT_W_MAX)
                x = rng.randint(40, self.W - 40 - w)
                y = top_y + rng.randint(0, STAGE_HEIGHT - 80)
                kind = "bouncy" if (rng.random() < bouncy_prob) else "solid"
                self.platforms.append(Platform(pygame.Rect(x, int(y), w, PLAT_H), kind))

        def random_platform():
            return rng.choice(self.platforms)

        for _ in range(NUM_KEYS_PER_LEVEL):
            p = random_platform()
            rx = rng.randint(p.rect.x + 12, max(p.rect.x + 12, p.rect.right - 28))
            self.pickups.append(Pickup(pygame.Rect(rx, p.rect.y - 26, 16, 16), "key"))

        for _ in range(NUM_SHARDS_PER_LEVEL):
            p = random_platform()
            rx = rng.randint(p.rect.x + 12, max(p.rect.x + 12, p.rect.right - 24))
            self.pickups.append(Pickup(pygame.Rect(rx, p.rect.y - 22, 12, 12), "shard"))

        for _ in range(NUM_DRILL_PICKUPS_PER_LEVEL):
            p = random_platform()
            rx = rng.randint(p.rect.x + 12, max(p.rect.x + 12, p.rect.right - 30))
            self.pickups.append(Pickup(pygame.Rect(rx, p.rect.y - 28, 18, 18), "drill"))

        door_y = self.level_start_y + ROOM_HEIGHT - 120
        door_plat = pygame.Rect(self.W // 2 - 240, int(door_y), 480, PLAT_H)
        self.platforms.append(Platform(door_plat, "solid"))
        self.door_rect = pygame.Rect(self.W // 2 - 65, int(door_y - 95), 130, 95)

        self.camera_y = max(0.0, self.py - self.H * 0.35)

    def reset_same_level_keep_resources(self):
        keep_timer = self.timer
        keep_drills = self.drills
        keep_seed = self.base_seed
        self.base_seed = keep_seed
        self.build_level(self.level_index)
        self.timer = keep_timer
        self.drills = keep_drills

    # ---------- state ----------
    def enter_level_card(self):
        self.state = "level_card"
        self.level_card_t = LEVEL_CARD_TIME

    # ---------- hitbox ----------
    def player_rect(self) -> pygame.Rect:
        # Stable invisible square used for collisions
        return pygame.Rect(int(self.px) - HITBOX_W // 2, int(self.py) - HITBOX_H // 2, HITBOX_W, HITBOX_H)

    def update(self, dt: float):
        self.land_squash_t = max(0.0, self.land_squash_t - dt)
        self.bounce_stretch_t = max(0.0, self.bounce_stretch_t - dt)

        if self.state in ("start", "intro"):
            return

        if self.state == "level_card":
            self.level_card_t -= dt
            if self.level_card_t <= 0:
                self.state = "play"
                self.start_music_if_needed()
            return

        if self.state != "play":
            return

        self.timer -= dt
        if self.timer <= 0:
            self.timer = 0
            self.state = "dead"
            return

        keys = pygame.key.get_pressed()

        ax = 0.0
        if keys[pygame.K_LEFT] or keys[pygame.K_a]:
            ax -= 1.0
        if keys[pygame.K_RIGHT] or keys[pygame.K_d]:
            ax += 1.0

        self.vx = ax * MOVE_SPEED
        self.step_phase += abs(self.vx) * dt * 0.03

        self.px += self.vx * dt
        self.px = clamp(self.px, HITBOX_W // 2, self.W - HITBOX_W // 2)

        # Mirror animation facing:
        # D/Right => face LEFT (flip)
        # A/Left  => face RIGHT (unflip)
        if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
            self.facing = -1
        elif keys[pygame.K_a] or keys[pygame.K_LEFT]:
            self.facing = 1

        if self.jump_intent is not None and self.can_jump:
            if self.jump_intent == "super":
                if self.drills > 0:
                    self.drills -= 1
                    self.vy = -2.0 * JUMP_VEL
                else:
                    self.vy = -JUMP_VEL
            else:
                self.vy = -JUMP_VEL
            self.can_jump = False

        self.jump_intent = None

        self.vy += GRAVITY * dt
        self.vy = min(self.vy, MAX_FALL)

        prev_y = self.py
        self.py += self.vy * dt

        pr = self.player_rect()
        landed_solid_this_frame = False
        drill_pressed = keys[pygame.K_DOWN] or keys[pygame.K_s]

        if self.vy >= 0:
            for plat in self.platforms:
                if plat.rect.top > pr.bottom + 120:
                    continue
                if plat.rect.bottom < pr.top - 200:
                    continue

                prev_bottom = prev_y + HITBOX_H / 2
                if prev_bottom <= plat.rect.top + 2 and pr.colliderect(plat.rect):
                    if drill_pressed and self.drills > 0:
                        self.drills -= 1
                        self.timer = max(0.0, self.timer - DRILL_DAMAGE_SECONDS)
                        self.py = plat.rect.bottom + HITBOX_H / 2
                        self.vy = min(self.vy + 260, MAX_FALL)
                        pr = self.player_rect()
                        continue

                    if plat.kind == "bouncy":
                        self.py = plat.rect.top - HITBOX_H / 2
                        self.vy = -self.bounce_strength()
                        self.bounce_stretch_t = 0.12
                        pr = self.player_rect()
                    else:
                        self.py = plat.rect.top - HITBOX_H / 2
                        self.vy = 0
                        landed_solid_this_frame = True
                        pr = self.player_rect()

        if landed_solid_this_frame:
            if not self.can_jump:
                self.land_squash_t = 0.14
            self.can_jump = True
        else:
            self.can_jump = False

        for pu in self.pickups:
            if pu.taken:
                continue
            if pr.colliderect(pu.rect):
                pu.taken = True
                if pu.kind == "key":
                    self.keys += 1
                elif pu.kind == "shard":
                    self.timer = clamp(self.timer + SHARD_BONUS, 0, self.timer_max)
                elif pu.kind == "drill":
                    self.drills += DRILL_PICKUP

        if pr.colliderect(self.door_rect):
            if self.keys >= KEYS_REQUIRED:
                self.build_level(self.level_index + 1)
            else:
                self.reset_same_level_keep_resources()
            self.enter_level_card()
            return

        self.camera_y = max(0.0, self.py - self.H * 0.35)

        if self.py > self.level_start_y + ROOM_HEIGHT + 650:
            self.state = "dead"

    # ---------- UI ----------
    def draw_time_bar(self):
        frac = self.timer / max(0.0001, self.timer_max)
        frac = clamp(frac, 0.0, 1.0)
        col = time_to_color(frac)

        pygame.draw.rect(self.screen, (40, 44, 58),
                         (self.BAR_X - 2, self.BAR_Y - 2, self.BAR_W + 4, self.BAR_H + 4),
                         border_radius=6)
        pygame.draw.rect(self.screen, (15, 16, 22),
                         (self.BAR_X, self.BAR_Y, self.BAR_W, self.BAR_H),
                         border_radius=6)

        fill_w = int(self.BAR_W * frac)
        if fill_w > 0:
            pygame.draw.rect(self.screen, col,
                             (self.BAR_X, self.BAR_Y, fill_w, self.BAR_H),
                             border_radius=6)

        label = self.font_small.render(f"CORE ENERGY  {self.timer:0.1f}s", True, FG)
        self.screen.blit(label, (self.BAR_X, self.BAR_Y + self.BAR_H + 6))

    # ---------- screens ----------
    def draw_start(self):
        self.draw_background()
        self.draw_text_center(self.huge, "DESCEND", 90, WHITE, shadow=True)
        lore = [
            "A golem descends into the furnace beneath the world, chasing the memory of home.",
            "The core inside you is fading. Every step down is a fight.",
        ]
        y = 260
        for line in lore:
            self.draw_text_center(self.font, line, y, WHITE, shadow=True)
            y += 30
        self.draw_text_center(self.mid, "PRESS ANY KEY", self.H - 120, WHITE, shadow=True)
        pygame.display.flip()

    def draw_intro(self):
        self.draw_background()
        self.draw_text_center(self.huge, "DESCEND", 90, WHITE, shadow=True)
        self.draw_text_center(self.big, "HOW TO PLAY", 190, WHITE, shadow=True)

        lines = [
            "Each level hides 3 keys. Reach the NEXT LEVEL door with all 3 keys to go deeper.",
            "Touch the door without keys and you redo the same level.",
            "",
            "Your Drill Power is a shared resource:",
            "Superjump (W): jump twice as high, costs 1 Drill Power",
            "Drill-through (Hold S/Down while landing): costs 1 Drill Power and 5 seconds",
            "",
            "Move: A/D or Left/Right",
            "Jump: Space or Up",
            "Reset: R (back to Level 0)",
            "Quit: Esc",
            "",
            "Core energy bar: Green is safe, yellow/orange is low, red is critical.",
        ]

        y = 270
        for line in lines:
            self.draw_text_center(self.font, line, y, WHITE, shadow=True)
            y += 28

        self.draw_text_center(self.mid, "PRESS ANY KEY", self.H - 120, WHITE, shadow=True)
        pygame.display.flip()

    def draw_level_card(self):
        self.draw_background()
        overlay = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 120))
        self.screen.blit(overlay, (0, 0))
        self.draw_text_center(self.big, f"LEVEL {self.level_index}", self.H // 2 - 40, WHITE, shadow=True)
        pygame.display.flip()

    # ---------- sprite overlay (stable hitbox) ----------
    def draw_player(self, pr: pygame.Rect, screen_y: int):
        # pr is HITBOX rect. We overlay sprite on it.
        # Everything snapped to integers so the sprite never shimmers.

        # Feet anchor point in SCREEN coords:
        feet_x = int(pr.centerx)
        feet_y = int(screen_y + pr.h + SPRITE_FEET_Y_OFFSET)

        if self.sprite_scaled is None:
            # debug capsule (invisible hitbox requested, so don't draw it)
            return

        base = self.sprite_scaled

        # mirror flip based on facing
        if self.facing < 0:
            base = pygame.transform.flip(base, True, False)

        # optional rotation (very small) around FEET pivot, stable
        # (rotation depends on vx but clamped)
        angle = clamp(self.vx / MOVE_SPEED, -1.0, 1.0) * 4.5  # subtle, stable

        # squash/stretch (applied to sprite image, hitbox stays fixed)
        sx, sy = 1.0, 1.0
        if self.land_squash_t > 0:
            t = ease_out(1.0 - self.land_squash_t / 0.14)
            sx *= lerp(1.10, 1.0, t)
            sy *= lerp(0.90, 1.0, t)
        if self.bounce_stretch_t > 0:
            t = ease_out(1.0 - self.bounce_stretch_t / 0.12)
            sx *= lerp(0.95, 1.0, t)
            sy *= lerp(1.07, 1.0, t)

        tw = max(1, int(base.get_width() * sx))
        th = max(1, int(base.get_height() * sy))
        base = pygame.transform.smoothscale(base, (tw, th))

        # Small bob (visual only) but integer snapped
        moving = abs(self.vx) > 20 and self.can_jump
        bob = int(round(math.sin(self.step_phase) * (2.0 if moving else 0.0)))

        # Pivot INSIDE image = feet point (bottom center)
        pivot_in_image = (base.get_width() // 2, base.get_height())

        # Place pivot at feet position (+ bob)
        pivot_screen = (feet_x, feet_y + bob)

        # Blit rotated about pivot (NO jitter)
        blit_rotate_about_pivot(self.screen, base, -angle, pivot_screen, pivot_in_image)

    # ---------- world ----------
    def draw_world(self):
        self.draw_background()

        # integer snap camera
        camy = int(round(self.camera_y))

        for plat in self.platforms:
            sy = plat.rect.y - camy
            if sy < -140 or sy > self.H + 140:
                continue
            r = pygame.Rect(plat.rect.x, int(sy), plat.rect.w, plat.rect.h)
            if plat.kind == "solid":
                pygame.draw.rect(self.screen, SOLID, r, border_radius=6)
            else:
                pygame.draw.rect(self.screen, BOUNCY, r, border_radius=6)
                pygame.draw.rect(self.screen, BOUNCY_HINT, r.inflate(-20, -10), 2, border_radius=6)

        dr = pygame.Rect(self.door_rect.x, int(self.door_rect.y - camy), self.door_rect.w, self.door_rect.h)
        pygame.draw.rect(self.screen, DOOR_COLOR, dr, 3, border_radius=12)
        door_label = self.font.render("NEXT LEVEL", True, DOOR_COLOR)
        self.screen.blit(door_label, (dr.centerx - door_label.get_width() // 2, dr.y - 22))

        if self.keys < KEYS_REQUIRED:
            hint = self.font_small.render(f"LOCKED: {self.keys}/{KEYS_REQUIRED} KEYS", True, (190, 200, 220))
            self.screen.blit(hint, (dr.centerx - hint.get_width() // 2, dr.y + dr.h + 8))

        for pu in self.pickups:
            if pu.taken:
                continue
            sy = pu.rect.y - camy
            if sy < -80 or sy > self.H + 80:
                continue
            r = pygame.Rect(pu.rect.x, int(sy), pu.rect.w, pu.rect.h)
            if pu.kind == "key":
                pygame.draw.rect(self.screen, KEY_COLOR, r, border_radius=3)
            elif pu.kind == "shard":
                pygame.draw.rect(self.screen, SHARD_COLOR, r, border_radius=3)
            elif pu.kind == "drill":
                pygame.draw.rect(self.screen, DRILL_COLOR, r, border_radius=3)

        pr = self.player_rect()
        px_screen = int(pr.x)
        py_screen = int(pr.y - camy)

        # Draw sprite OVER invisible hitbox
        self.draw_player(pr, py_screen)

        # Core glow based on hitbox (stable)
        frac = self.timer / max(0.0001, self.timer_max)
        frac = clamp(frac, 0.0, 1.0)
        core_col = time_to_color(frac)

        pulse = 1.0 + 0.12 * math.sin(pygame.time.get_ticks() * 0.01)
        outer = int(10 * pulse)
        inner = 6

        core_x = int(pr.centerx + CORE_OFFSET_X)
        core_y = int(py_screen + int(pr.h * CORE_FACTOR_Y))

        pygame.draw.circle(self.screen, core_col, (core_x, core_y), outer)
        pygame.draw.circle(self.screen, (20, 20, 26), (core_x, core_y), inner)

        hud = f"Level {self.level_index}   Keys {self.keys}/{KEYS_REQUIRED}   Drill Power {self.drills}   Bounce {int(self.bounce_strength())}"
        self.screen.blit(self.font.render(hud, True, FG), (18, 14))
        self.draw_time_bar()

        pygame.display.flip()

    def draw_dead(self):
        self.draw_world()
        overlay = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 170))
        self.screen.blit(overlay, (0, 0))
        self.draw_text_center(self.big, "YOU CRUMBLED.", self.H // 2 - 90, (255, 90, 90), shadow=True)
        self.draw_text_center(self.mid, "PRESS R FOR LEVEL 0", self.H // 2 + 10, WHITE, shadow=True)
        pygame.display.flip()

    def draw(self):
        if self.state == "start":
            self.draw_start()
        elif self.state == "intro":
            self.draw_intro()
        elif self.state == "level_card":
            self.draw_level_card()
        elif self.state == "play":
            self.draw_world()
        else:
            self.draw_dead()

    # ---------- main loop ----------
    def run(self):
        while True:
            dt = self.clock.tick(FPS) / 1000.0

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    pygame.quit()
                    sys.exit(0)

                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        pygame.quit()
                        sys.exit(0)

                    if event.key == pygame.K_r:
                        self.restart_to_level0()

                    if self.state == "play":
                        if event.key in (pygame.K_SPACE, pygame.K_UP):
                            self.jump_intent = "normal"
                        elif event.key == pygame.K_w:
                            self.jump_intent = "super"

                    if self.state == "start":
                        self.state = "intro"
                    elif self.state == "intro":
                        self.build_level(0)
                        self.enter_level_card()

            self.update(dt)
            self.draw()


if __name__ == "__main__":
    Game().run()