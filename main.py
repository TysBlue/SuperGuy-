"""
main.py — Superman Flight prototype

CONTROLS (webcam only):
  Raise fist above head (hold ~0.35s)   → launch into the air
  Both arms stretched straight forward  → fly
  Drop arms                             → stop (gravity)
  Tilt left / right                     → bank and turn
  Raise / lower both arms               → climb / dive
  Pull one hand back then punch forward → shoot fireball
  ESC                                   → quit
"""

import os, math, random, subprocess
import pygame.mixer
from PIL import Image as PilImage
from ursina import *
# Import after ursina so aliases survive ursina's wildcard export
from panda3d.core import DirectionalLight as _PDLight
from panda3d.core import AmbientLight as _PALight
from panda3d.core import Vec4 as _PVec4
from hand_tracker import HandTracker
from sound_gen import generate_all as _gen_sounds

# ── Paths ─────────────────────────────────────────────────────────────────────

_HERE = os.path.dirname(os.path.abspath(__file__))

# ── Grid texture generator ────────────────────────────────────────────────────

def _make_grid(filename, size=512, cells=16, bg=(40,100,25), line=(68,148,42), lw=2):
    path = os.path.join(_HERE, filename)
    if os.path.exists(path):
        return path
    img  = PilImage.new('RGB', (size, size), bg)
    px   = img.load()
    step = size // cells
    for i in range(0, size, step):
        for w in range(lw):
            for j in range(size):
                if i + w < size:
                    px[i + w, j] = line
                    px[j, i + w] = line
    img.save(path)
    return path

# Three distinct grid textures so each surface type reads differently
_grid_ground   = _make_grid('grid_ground.png',   bg=(35, 90, 22),   line=(60,135,38))
_grid_rock     = _make_grid('grid_rock.png',      bg=(85, 70, 55),   line=(130,110,85))
_grid_building = _make_grid('grid_building.png',  bg=(140,145,155),  line=(195,200,215))

# ── Sound ─────────────────────────────────────────────────────────────────────

_gen_sounds(_HERE)

pygame.mixer.pre_init(22050, -16, 1, 512)
pygame.mixer.init()

_sfx = {}
for _n in ('wind', 'whoosh', 'explode', 'launch', 'rush'):
    _p = os.path.join(_HERE, f'{_n}.wav')
    if os.path.exists(_p):
        _sfx[_n] = pygame.mixer.Sound(_p)

_wind_ch  = pygame.mixer.Channel(0)
_intro_ch = pygame.mixer.Channel(1)

if 'wind' in _sfx:
    _wind_ch.play(_sfx['wind'], loops=-1)
    _wind_ch.set_volume(0)

def _play(name):
    if name in _sfx:
        _sfx[name].play()

def _wind_vol(v):
    _wind_ch.set_volume(max(0.0, min(0.8, float(v))))

# ── Tuning ────────────────────────────────────────────────────────────────────

LAUNCH_VEL         = 60
INTRO_LAUNCH_VEL   = 120
INTRO_DURATION     = 4.0
FLY_GRACE          = 2.0

# Speed: level arms = cruise, nose-down = sprint (but not insane)
SPEED_LEVEL    = 55     # m/s at level flight
SPEED_RANGE    = 80     # max extra when nose-down (total max ~135)
SPEED_MIN      = 20
SPEED_MAX      = 135
SPEED_RAMP     = 3.0
SPEED_DECAY    = 2.0

MAX_YAW_RATE   = 60
MAX_PITCH_RATE = 80     # increased — easier to pitch up
YAW_EASE       = 4.0
PITCH_EASE     = 6.0    # more responsive pitch
BANK_MAX       = 35
BANK_EASE      = 6.0
BANK_LEVEL     = 3.0

GRAVITY        = 18
ALT_FLOOR      = 1
ALT_CEILING    = 600

FIREBALL_SPEED = 180
FIREBALL_RANGE = 800
CRASH_SPEED    = 40

# ── App ───────────────────────────────────────────────────────────────────────

app = Ursina(title="Superman Flight", vsync=True, development_mode=False)
window.color               = color.rgb(100, 160, 230)
window.exit_button.visible = False
window.fps_counter.enabled = True

Sky(color=color.rgb(100, 160, 230))

# ── Lighting (Panda3D directional + ambient for depth/shading) ────────────────

_sun = _PDLight('sun')
_sun.setColor(_PVec4(1.0, 0.92, 0.78, 1))
_sun_np = render.attachNewNode(_sun)
_sun_np.setHpr(220, -55, 0)
render.setLight(_sun_np)

_amb = _PALight('ambient')
_amb.setColor(_PVec4(0.30, 0.33, 0.42, 1))
_amb_np = render.attachNewNode(_amb)
render.setLight(_amb_np)

# ── World ─────────────────────────────────────────────────────────────────────

Entity(model="plane", scale=(3000, 1, 3000), y=0,
       texture=_grid_ground, texture_scale=(80, 80))

rng = random.Random(42)

# Spawn is at (0, 2, 0) — keep a clear radius so the player never launches into an obstacle
def _clear(x, z, r):
    return math.sqrt(x*x + z*z) > r

for _ in range(45):     # mountains — skip any within 120 units of spawn
    x, z = rng.uniform(-700, 700), rng.uniform(-700, 700)
    if not _clear(x, z, 120):
        continue
    h = rng.uniform(12, 65)
    w = rng.uniform(15, 45)
    Entity(model="cube", position=(x, h/2, z), scale=(w, h, w),
           texture=_grid_rock, texture_scale=(5, 5),
           collider='box')

for _ in range(4):      # lakes — skip near spawn
    x, z = rng.uniform(-400, 400), rng.uniform(-400, 400)
    if not _clear(x, z, 80):
        continue
    Entity(model="plane", position=(x, 0.3, z),
           scale=(rng.uniform(50,130), 1, rng.uniform(50,130)),
           color=color.rgb(25, 85, 175))

for _ in range(100):    # trees — skip near spawn
    x, z = rng.uniform(-550, 550), rng.uniform(-550, 550)
    if not _clear(x, z, 60):
        continue
    Entity(model="cube",   position=(x, 3,   z), scale=(0.9, 6, 0.9),
           color=color.rgb(90, 60, 30))
    Entity(model="sphere", position=(x, 7.5, z), scale=4.5,
           color=color.rgb(20, rng.randint(75,115), 20))

for _ in range(22):     # city buildings — offset so spawn area is clear
    x, z = rng.uniform(-90, 90) + 250, rng.uniform(-90, 90) + 150
    h    = rng.uniform(6, 28)
    w    = rng.uniform(5, 12)
    Entity(model="cube", position=(x, h/2, z), scale=(w, h, w),
           texture=_grid_building, texture_scale=(2, 2),
           collider='box')

# Skyscrapers — tall landmarks visible from distance
for sx, sz, sw, sh in [(260, 180, 18, 160),
                        (220, 220, 14, 200),
                        (310, 140, 20, 140),
                        (190, 260, 16, 180),
                        (270, 100, 22, 220)]:
    Entity(model="cube", position=(sx, sh/2, sz), scale=(sw, sh, sw),
           texture=_grid_building, texture_scale=(3, 3), collider='box')
    # Roof accent
    Entity(model="cube", position=(sx, sh + 5, sz), scale=(sw*0.4, 10, sw*0.4),
           color=color.rgb(255, 80, 30))

# ── Arch gates (fly-through for "Booya!") ─────────────────────────────────────

arches = []   # list of gate dicts for fly-through detection

def _make_arch(cx, cz, gap_w=42, inner_h=70, pillar_w=6, depth=10):
    """Two pillars + crossbar. Returns gate detection dict."""
    total_w = gap_w + pillar_w * 2
    total_h = inner_h + pillar_w

    # Left pillar
    Entity(model="cube",
           position=(cx - gap_w/2 - pillar_w/2, total_h/2, cz),
           scale=(pillar_w, total_h, depth),
           texture=_grid_building, texture_scale=(1, 4), collider='box')
    # Right pillar
    Entity(model="cube",
           position=(cx + gap_w/2 + pillar_w/2, total_h/2, cz),
           scale=(pillar_w, total_h, depth),
           texture=_grid_building, texture_scale=(1, 4), collider='box')
    # Crossbar
    Entity(model="cube",
           position=(cx, inner_h + pillar_w/2, cz),
           scale=(total_w, pillar_w, depth),
           texture=_grid_building, texture_scale=(4, 1), collider='box')
    # Glowing frame outline so it's obvious
    Entity(model="cube",
           position=(cx, inner_h/2, cz),
           scale=(total_w + 1, inner_h + 1, depth * 0.3),
           color=color.rgba(255, 200, 0, 60))

    arches.append({
        'cx': cx, 'cz': cz,
        'x_half': gap_w / 2,
        'y_max':  inner_h,
        'z_half': depth / 2 + 8,
        'cooldown': 0.0,
    })

_make_arch( 200,   0,  gap_w=48, inner_h=65)
_make_arch(-180, 160,  gap_w=52, inner_h=80)
_make_arch(  50, 280,  gap_w=44, inner_h=60)
_make_arch(-120, -200, gap_w=56, inner_h=90)

# ── Player ────────────────────────────────────────────────────────────────────

player          = Entity()
camera.parent   = player
camera.position = Vec3(0, 0, 0)
camera.rotation = Vec3(0, 0, 0)
camera.fov      = 115              # wide FOV — feels fast and open
player.position = Vec3(0, 2, 0)

mouse.locked  = False
mouse.visible = True

# ── Wind streaks (spawned at launch, player flies through them) ───────────────

_streak_rng  = random.Random(99)
_wind_streaks = []

def _spawn_wind_streaks():
    base_y = player.y
    for i in range(14):
        ang = _streak_rng.uniform(0, 360)
        d   = _streak_rng.uniform(3, 11)
        e   = Entity(
            model="quad",
            position=(d * math.cos(math.radians(ang)),
                      base_y + 6 + i * 9,
                      d * math.sin(math.radians(ang))),
            scale=(_streak_rng.uniform(10, 25), 0.08, 1),
            color=color.rgba(255, 255, 255, 45),
            rotation_y=_streak_rng.uniform(0, 360),
        )
        _wind_streaks.append(e)

# ── HUD ───────────────────────────────────────────────────────────────────────

Entity(parent=camera.ui, model="quad", scale=(0.56, 0.26),
       position=(-0.60, 0.43), color=color.rgba(0, 0, 0, 110))

status_txt = Text(parent=camera.ui, text="Raise your fist to the sky to launch!",
                  position=(-0.85, 0.49), scale=1.1,  color=color.white)
alt_txt    = Text(parent=camera.ui, text="ALT   0 m",
                  position=(-0.85, 0.44), scale=1.1,  color=color.lime)
spd_txt    = Text(parent=camera.ui, text="SPD   0 m/s",
                  position=(-0.85, 0.40), scale=1.1,  color=color.cyan)
conf_txt   = Text(parent=camera.ui, text="CAM  --",
                  position=(-0.85, 0.36), scale=0.95, color=color.rgba(200,200,200,200))

Text(parent=camera.ui,
     text="ESC = quit  |  Fist to sky = launch  |  Pull back + punch = fireball",
     position=(0, -0.47), scale=0.72, origin=(0, 0),
     color=color.rgba(255, 255, 255, 110))

# ── Explosion ─────────────────────────────────────────────────────────────────

def explode(pos):
    _play('explode')
    outer = Entity(model="sphere", position=pos, scale=1,   color=color.white)
    outer.animate_color(color.rgba(255, 80, 0, 0),   duration=0.6)
    outer.animate_scale(14, duration=0.6)
    invoke(destroy, outer, delay=0.7)
    inner = Entity(model="sphere", position=pos, scale=0.5, color=color.yellow)
    inner.animate_color(color.rgba(255, 200, 0, 0),  duration=0.35)
    inner.animate_scale(6,  duration=0.35)
    invoke(destroy, inner, delay=0.45)

# ── Fireball ──────────────────────────────────────────────────────────────────

class Fireball(Entity):
    def __init__(self, position, direction):
        super().__init__(model="sphere", scale=0.7, position=position,
                         color=color.orange)
        Entity(model="sphere", scale=2.2, parent=self,
               color=color.rgba(255, 140, 0, 70))
        self.direction = Vec3(direction).normalized()
        self.origin    = Vec3(position)
        self._dead     = False

    def update(self):
        if self._dead:
            return
        self.position += self.direction * FIREBALL_SPEED * time.dt
        hit_ground = self.y < 0.5
        hit_obj    = raycast(self.world_position, self.direction,
                             distance=FIREBALL_SPEED * time.dt * 3,
                             ignore=[self, player]).hit
        too_far    = (self.position - self.origin).length() > FIREBALL_RANGE
        if hit_ground or hit_obj or too_far:
            self._dead = True
            if hit_ground or hit_obj:
                explode(Vec3(self.position))
            destroy(self)

# ── Player crash ──────────────────────────────────────────────────────────────

_crashed = False

def _player_crash():
    global _crashed, speed, vert_vel, fly_grace, yaw_rate, pitch_rate
    if _crashed:
        return
    _crashed   = True
    explode(Vec3(player.world_position))
    speed      = 0.0
    vert_vel   = 0.0
    fly_grace  = 0.0
    yaw_rate   = 0.0
    pitch_rate = 0.0
    _wind_vol(0)
    status_txt.text  = "CRASHED!  Respawning..."
    status_txt.color = color.red
    invoke(_respawn, delay=2.0)

def _respawn():
    global _crashed, vert_vel
    _crashed         = False
    vert_vel         = 0.0
    player.position  = Vec3(0, 100, 0)
    status_txt.text  = "Stretch arms FORWARD to fly!"
    status_txt.color = color.white

# ── Flight state ──────────────────────────────────────────────────────────────

yaw        = 0.0
pitch      = 0.0
bank       = 0.0
yaw_rate   = 0.0
pitch_rate = 0.0
speed      = 0.0
vert_vel   = 0.0
fly_grace  = 0.0

# game_state: 'waiting' → 'launching' → 'playing'
game_state   = 'waiting'
intro_timer  = 0.0

# ── Hand tracker ──────────────────────────────────────────────────────────────

tracker = HandTracker(show_preview=True)
tracker.start()

# ── Game loop ─────────────────────────────────────────────────────────────────

def update():
    global yaw, pitch, bank, yaw_rate, pitch_rate
    global speed, vert_vel, fly_grace
    global game_state, intro_timer, _crashed

    dt = time.dt

    state      = tracker.get_state()
    raw_flying = state["is_flying"]
    ctrl_pitch = state["pitch"]
    ctrl_roll  = state["roll"]
    conf       = state["confidence"]
    fire_l, fire_r = tracker.consume_fire_events()
    launch_evt     = tracker.consume_launch_event()

    # ── WAITING — stand on ground, prompt player to launch ───────────────────
    if game_state == 'waiting':
        status_txt.text  = "Raise your fist to the sky to launch!"
        status_txt.color = color.white
        # Keep player grounded
        player.y = ALT_FLOOR + 1

        if launch_evt:
            # Player triggered the launch — camera snaps to look straight up
            pitch          = -90.0
            camera.rotation_x = pitch
            vert_vel       = INTRO_LAUNCH_VEL
            game_state     = 'launching'
            intro_timer    = 0.0
            _spawn_wind_streaks()
            _play('launch')
            if 'rush' in _sfx:
                _intro_ch.play(_sfx['rush'])

        alt_txt.text  = "ALT  0 m"
        spd_txt.text  = "SPD  0 m/s"
        bar = "█" * int(conf * 10) + "░" * (10 - int(conf * 10))
        conf_txt.text = f"CAM  {bar}"
        return

    # ── LAUNCHING — ascending, camera pans from up to forward ────────────────
    if game_state == 'launching':
        intro_timer += dt
        status_txt.text  = "Get ready..."
        status_txt.color = color.white

        # Pan camera from looking-up (-90°) toward level (0°) over ~3s
        pitch = lerp(pitch, 0.0, 1.2 * dt)
        camera.rotation_x = pitch

        # Gravity on ascending player
        vert_vel  -= GRAVITY * dt
        player.y  += vert_vel * dt
        player.y   = max(player.y, ALT_FLOOR)

        # Wind swells in as we rise
        _wind_vol(min(intro_timer / 2.0, 0.5))

        if intro_timer >= INTRO_DURATION:
            for _s in _wind_streaks:
                destroy(_s)
            game_state = 'playing'
            status_txt.text  = "Stretch arms FORWARD to fly!"
            status_txt.color = color.white

        alt_txt.text  = f"ALT  {max(0.0, player.y - ALT_FLOOR):.0f} m"
        spd_txt.text  = f"SPD  {max(0.0, vert_vel):.0f} m/s"
        bar = "█" * int(conf * 10) + "░" * (10 - int(conf * 10))
        conf_txt.text = f"CAM  {bar}"
        return

    # ── PLAYING ───────────────────────────────────────────────────────────────

    if _crashed:
        return

    # Grace period
    if raw_flying:
        fly_grace = FLY_GRACE
    else:
        fly_grace = max(0.0, fly_grace - dt)
    flying = raw_flying or fly_grace > 0.0

    # Manual launch jump when on ground
    if launch_evt and not flying:
        vert_vel = LAUNCH_VEL
        _play('launch')

    # Fireballs
    if fire_l:
        _play('whoosh')
        Fireball(position=player.position + camera.forward*2 + camera.right*-1.2 + Vec3(0,-0.8,0),
                 direction=camera.forward)
    if fire_r:
        _play('whoosh')
        Fireball(position=player.position + camera.forward*2 + camera.right*1.2 + Vec3(0,-0.8,0),
                 direction=camera.forward)

    if flying:
        status_txt.text  = ">>>  FLYING  <<<"
        status_txt.color = color.yellow

        yaw_rate   = lerp(yaw_rate,   ctrl_roll  * MAX_YAW_RATE,   YAW_EASE   * dt)
        pitch_rate = lerp(pitch_rate, ctrl_pitch * MAX_PITCH_RATE, PITCH_EASE * dt)

        yaw   += yaw_rate   * dt
        pitch -= pitch_rate * dt
        pitch  = clamp(pitch, -75, 75)

        norm_yaw = yaw_rate / MAX_YAW_RATE
        bank = lerp(bank, norm_yaw * BANK_MAX, BANK_EASE * dt)

        lean         = clamp(pitch / 75.0, -1.0, 1.0)
        target_speed = clamp(SPEED_LEVEL + lean * SPEED_RANGE, SPEED_MIN, SPEED_MAX)
        speed = lerp(speed, target_speed, SPEED_RAMP * dt)

        player.rotation_y = yaw
        camera.rotation_x = pitch
        camera.rotation_z = bank

        # Collision check — raycast ahead
        if speed > CRASH_SPEED:
            look_dist = max(6.0, speed * 0.15)
            if raycast(player.world_position, camera.forward,
                       distance=look_dist, ignore=[player]).hit:
                _player_crash()
                return

        player.position += camera.forward * speed * dt
        player.y = clamp(player.y, ALT_FLOOR, ALT_CEILING)
        vert_vel = 0.0

        # Ground crash at speed
        if player.y <= ALT_FLOOR + 0.5 and speed > CRASH_SPEED:
            _player_crash()
            return

        _wind_vol(0.15 + (speed / SPEED_MAX) * 0.65)

    else:
        status_txt.text  = "Stretch arms FORWARD to fly!"
        status_txt.color = color.white

        yaw_rate   = lerp(yaw_rate,   0, YAW_EASE   * dt)
        pitch_rate = lerp(pitch_rate, 0, PITCH_EASE  * dt)
        speed      = lerp(speed,      0, SPEED_DECAY * dt)

        vert_vel -= GRAVITY * dt
        player.y += vert_vel * dt
        if player.y <= ALT_FLOOR:
            player.y = ALT_FLOOR
            vert_vel = 0.0

        pitch = lerp(pitch, 0, 2.0 * dt)
        bank  = lerp(bank,  0, BANK_LEVEL * dt)
        camera.rotation_x = pitch
        camera.rotation_z = bank

        _wind_vol(0.0)

    # ── Arch fly-through detection ────────────────────────────────────────────
    for arch in arches:
        if arch['cooldown'] > 0:
            arch['cooldown'] -= dt
            continue
        if (abs(player.x - arch['cx']) < arch['x_half'] and
                ALT_FLOOR < player.y < arch['y_max'] and
                abs(player.z - arch['cz']) < arch['z_half']):
            subprocess.Popen(['say', '-v', 'Alex', 'Booya!'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            status_txt.text  = "BOOYA!"
            status_txt.color = color.yellow
            arch['cooldown'] = 4.0
            invoke(lambda: setattr(status_txt, 'text',
                                   '>>>  FLYING  <<<' if flying else 'Stretch arms FORWARD to fly!'),
                   delay=2.0)

    alt_txt.text  = f"ALT  {max(0.0, player.y - ALT_FLOOR):.0f} m"
    spd_txt.text  = f"SPD  {speed:.0f} m/s"
    bar           = "█" * int(conf * 10) + "░" * (10 - int(conf * 10))
    conf_txt.text = f"CAM  {bar}"


def input(key):
    if key == "escape":
        pygame.mixer.stop()
        tracker.stop()
        application.quit()


app.run()
