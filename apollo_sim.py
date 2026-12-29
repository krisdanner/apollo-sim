"""Apollo 11 • DSKY e treino de descida do Eagle. Execute: python3.12 apollo_sim.py"""
import math
import os
from pathlib import Path
import random
import select
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from functools import lru_cache

os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
try:
    import pygame as pg
except ModuleNotFoundError as exc:
    # Neste Windows o primeiro python no PATH é o do MSYS2, sem pygame.
    if exc.name != "pygame" or __name__ != "__main__" or sys.version_info[:2] == (3, 12):
        raise
    raise SystemExit(subprocess.call(["python3.12", *sys.argv]))

ROOT = Path(__file__).resolve().parent
ADDR = ("127.0.0.1", 19697)
KEYS = dict(zip("123456789", range(1, 10)))
KEYS.update({"0": 16, "VERB": 17, "RSET": 18, "KEY REL": 25, "+": 26,
             "-": 27, "ENTR": 28, "CLR": 30, "NOUN": 31})
DIGITS = dict(zip((21, 3, 25, 27, 15, 30, 28, 19, 29, 31), "0123456789"))


def packet(channel, value, mask=False):
    # agc_utilities.c: FormIoPacket. 00uccccc 01cccvvv 10vvvvvv 11vvvvvv
    return bytes(((int(mask) << 5) | channel >> 3,
                  64 | (channel & 7) << 3 | value >> 12,
                  128 | (value >> 6 & 63), 192 | (value & 63)))


def masked(channel, bits, value):
    return packet(channel, bits, True) + packet(channel, value & bits)


def frames(buf):
    # TCP pode fragmentar ou agrupar pacotes. Ignora também os pings FF.
    while len(buf) >= 4:
        a, b, c, d = buf[:4]
        if (a >> 6, b >> 6, c >> 6, d >> 6) != (0, 1, 2, 3):
            del buf[0]
            continue
        del buf[:4]
        if not a & 32:
            yield a << 3 | (b >> 3 & 7), (b & 7) << 12 | (c & 63) << 6 | (d & 63)


@contextmanager
def emulator():
    exe = ROOT / "yaAGC/yaAGC.exe"
    rom = ROOT / "Luminary099/Luminary099.bin"
    if rom.stat().st_size != 73728:
        raise ValueError("Tamanho incorreto da ROM Luminary099.")
    with socket.socket() as probe:
        probe.settimeout(.2)
        if probe.connect_ex(ADDR) == 0:
            raise RuntimeError("Porta 19697 ocupada. Feche a outra instância do yaAGC.")
    # Cada voo tem seu próprio diretório para os dumps periódicos do yaAGC.
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.Popen([str(exe), "--nodebug", "--interlace=2", f"--exec={rom}"], cwd=tmp,
                                env=dict(os.environ, APOLLO_SIM_DPS="1"),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            end = time.monotonic() + 8
            while proc.poll() is None and time.monotonic() < end:
                try:
                    sock = socket.create_connection(ADDR, timeout=.15)
                except OSError:
                    continue
                with sock:
                    # The first TCP connection can reset during Windows startup.
                    # Wait for the initial channel snapshot before enabling input.
                    try:
                        sock.settimeout(.9)
                        if not sock.recv(4, socket.MSG_PEEK):
                            continue
                    except OSError:
                        continue
                    sock.settimeout(.2)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    yield sock
                return
            raise RuntimeError("Falha ao iniciar yaAGC na porta 19697.")
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait()


def clamp(x, low=0, high=1):
    return max(low, min(x, high))


class Panel:
    def __init__(self):
        self.buf = bytearray()
        self.digits = [" "] * 21
        self.sign = [False] * 6
        self.lamps = self.ch11 = self.ch163 = 0
        self.engine = False
        self.demand = 0
        self.rod = None
        self.samples = self.trainer = 0
        self.failed = False
        self.program = None
        self.training_v37 = True

    def read(self, sock):
        while select.select([sock], [], [], 0)[0]:
            data = sock.recv(8192)
            if not data:
                raise ConnectionError("O yaAGC encerrou a conexão.")
            self.buf.extend(data)
            for ch, v in frames(self.buf):
                self.receive(ch, v)

    def receive(self, ch, v):
        if ch == 0o10:
            r = v >> 11
            if r == 12:
                self.lamps = v
            elif 1 <= r <= 11:
                # PROG, VERB, NOUN, R1..R3; relé 8 só tem o dígito direito.
                i = 2 * (11 - r) - (r <= 8)
                if r != 8:
                    self.digits[i] = DIGITS.get(v >> 5 & 31, " ")
                self.digits[i + 1] = DIGITS.get(v & 31, " ")
                if r in (7, 6, 5, 4, 2, 1):
                    self.sign[(7, 6, 5, 4, 2, 1).index(r)] = bool(v & 1024)
        elif ch == 0o11:
            self.ch11 = v
            if v & 0o20000:
                self.engine = False
            elif v & 0o10000:
                self.engine = True
        elif ch == 0o163:
            self.ch163 = v
        elif ch == 0o140:
            self.trainer = v
        elif ch == 0o155 and v & 0o40000 and self.training_v37:
            code = f"P{v & 0o37777:02d}"
            if code in SCENARIOS:
                self.program = code
        elif ch == 0o156:
            self.rod = (v - 32767 if v & 16384 else v) / 1000
        elif ch == 0o157:
            self.samples += 1
            self.failed = bool(v)
        elif ch == 0o164:  # Extensão local de SocketAPI.c; complemento de um.
            delta = v - 32767 if v & 16384 else v
            self.demand = clamp(self.demand + delta, 0, 3841)

    def lights(self):
        a, b, c = self.lamps, self.ch11, self.ch163
        return {"UPLINK ACTY": b & 4, "NO ATT": a & 8, "STBY": c & 256,
                "KEY REL": c & 16, "OPR ERR": c & 64, "TEMP": c & 8,
                "GIMBAL LOCK": a & 32, "PROG": a & 256, "RESTART": c & 128,
                "TRACKER": a & 128, "ALT": a & 16, "VEL": a & 4}


def signed(n):
    n = clamp(round(n), -16383, 16383)
    return 32767+n if n < 0 else n


# Training initial conditions, not historical mission dumps.
SCENARIOS = {
    "P00": (180., -6., 850.),
    "P63": (1350., -23., 1700.),
    "P64": (280., -7., 950.),
    "P66": (60., -1.5, 690.),
    "P67": (35., -1.4, 600.),
}


class Flight:
    def __init__(self, phase="P00"):
        self.phase = phase
        self.h, self.v, self.fuel = SCENARIOS[phase]
        self.scale = max(60, self.h)
        self.mode, self.state = "LOCAL", "PRONTO"
        self.power = self.elapsed = self.residual = self.count = 0
        self.manual = .31
        self.angle = self.x = self.vx = self.side_residual = 0.
        self.nav_h, self.nav_v, self.nav_vx = self.h, self.v, self.vx
        self.armed = self.running = self.radar = self.pgns = True
        self.hold = phase in ("P66", "P67")
        self.sample = self.telemetry = 0.
        self.sent = 0
        self.request = -1.5
        self.pending = b""
        if phase != "P00":
            self.mode = {"P66":"ROD", "P67":"MANUAL"}.get(phase, "LOCAL")
            self.manual = self.power = (7200+self.fuel)*1.62/43455

    def switches(self):
        control = (0 if self.armed else 4) | (16 if self.mode=="MANUAL" else 0)
        control |= 0 if self.pgns else 512
        return (masked(0o30, 0o1024, control)
                + masked(0o31, 0o30000, 0o20000 if self.hold else 0o10000)
                + masked(0o33, 0o760, 0o40 if self.radar else 0o760))

    def sync(self, panel):
        self.sent = panel.samples = 0
        panel.rod, panel.failed = None, False
        self.sample = self.telemetry = 0.
        if self.mode == "ROD":
            panel.demand = round(3467*self.power)
        number = int(self.phase[1:]) if self.phase != "P00" else 0
        self.pending += packet(0o141, signed(self.request*1000)) + packet(0o140, number)
        if number:
            self.pending += self.switches() + self.sensors(False)

    def sensors(self, guide):
        # Radar de baixa escala, antena na posição 2. Dados quantizados em
        # unidades do Luminary (ASSEMBLY_AND_OPERATION_INFORMATION, W a Z).
        angle = math.radians(self.angle)
        axial = self.v*math.cos(angle) + self.vx*math.sin(angle)
        lateral = self.vx*math.cos(angle) - self.v*math.sin(angle)
        lr = (12288-round(axial/(.644*.3048)), 12288+round(lateral/(1.212*.3048)),
              12288, round(self.h/(.3048*1.079*math.cos(angle))))
        values = {0o142:round(self.nav_h*10), 0o143:signed(self.nav_v*100),
                  0o151:round(7200+self.fuel), 0o152:round(self.angle*32768/360)&32767,
                  0o153:signed(self.nav_vx*100), 0o154:int(self.radar)}
        if self.radar:
            values.update(enumerate(lr, 0o144))
        return (b"".join(packet(ch,clamp(val,0,32767)) for ch,val in values.items())
                + packet(0o150, int(guide)))

    def select(self, phase, panel):
        if phase == "P66" and not self.pgns:
            return
        self.phase = phase
        self.mode = {"P66":"ROD","P67":"MANUAL"}.get(phase,"LOCAL")
        self.manual = self.power
        self.request = -1.5
        self.sync(panel)

    def command(self, key, panel):
        if self.state not in ("PRONTO","DESCIDA"):
            return
        if key == "INICIAR":
            if self.running or self.phase=="P00":
                self.state = "DESCIDA"
            return
        if self.phase == "P00":
            if key in ("LOCAL","MANUAL","AGC"):
                if key=="MANUAL" and self.state=="DESCIDA":
                    self.manual = self.power
                self.mode = key
                self.pending += masked(0o30, 0o24, 0 if key=="AGC" else 0o24)
            return
        if key in ("MAIS","MENOS") and self.mode=="ROD":
            delta = .3048 if key=="MAIS" else -.3048
            if -8 <= self.request+delta <= 3:
                self.request += delta
                self.pending += masked(0o16, 0o140, 0o40 if delta>0 else 0o100) + packet(0o16,0)
        elif key == "ARM":
            self.armed = not self.armed
            if not self.armed:
                self.command("STOP",panel)
        elif key == "STOP":
            self.running = False
            self.power = 0
            self.select("P67",panel)
        elif key == "START" and self.armed and not self.running and self.fuel:
            self.running = True
            self.manual = (7200+self.fuel)*1.62/43455
        elif key == "RADAR":
            self.radar = not self.radar
            self.pending += self.sensors(False)
        elif key == "HOLD":
            self.hold = not self.hold
        elif key == "PGNS":
            self.pgns = not self.pgns
            if not self.pgns:
                self.select("P67",panel)
        elif key == "MANUAL":
            self.select("P67",panel)
        elif key == "ROD" and self.mode!="ROD" and self.running:
            self.select("P66",panel)
        elif key == "ABORT" and self.state=="DESCIDA":
            self.pending += masked(0o30,1,0)
            self.state = "ABORTANDO"
            self.mode = "RESGATE"
            self.armed = self.running = True
            self.hold = False
        self.pending += self.switches()

    def flush(self):
        out,self.pending = self.pending,b""
        return out

    def step(self, dt, panel):
        # Split a frame at the exact boundary of the 100-centisecond PIPA window.
        if self.mode=="ROD" and self.state=="DESCIDA" and self.sample+dt>1.00000001:
            first = 1-self.sample
            return self.step(first,panel) + self.step(dt-first,panel)
        output = self.flush()
        if self.state not in ("DESCIDA","ABORTANDO"):
            return output
        self.elapsed += dt
        mass = 7200 + self.fuel
        if not self.hold:
            aim = clamp(-self.vx*10,-20,20)
            self.angle += clamp(aim-self.angle, -18*dt, 18*dt)
        theta = math.radians(self.angle)
        # FMAXPOS = 3467 pulsos; FRATE = 32 pulsos/centissegundo.
        if self.mode == "ROD":
            if panel.failed or self.sent-panel.samples>=2:
                self.state="FALHA P66"
                return output
            target = clamp(panel.demand / 3467, .1, 1)
        elif self.mode == "RESGATE":
            target = 1.
        elif self.mode == "AGC":
            target = clamp(panel.demand / 3467, .1, 1) if panel.engine else 0
        elif self.mode == "MANUAL":
            target = self.manual
        else:
            ref = -min(6, math.sqrt(.64 + .36 * self.h))
            if self.phase in ("P63","P64"):
                ref = -math.sqrt(2.25 + .38*max(0,self.h-65))
            target = clamp((1.62 + .95 * (ref - self.v)) * mass / (43455*math.cos(theta)))
        self.power += clamp(target - self.power, -dt * .923, dt * .923)
        if not self.running or (self.mode == "AGC" and not panel.engine):
            self.power = 0
        force = min(43455 * self.power, self.fuel * 3050 / dt)
        self.power = force / 43455
        self.fuel = max(0, self.fuel - force * dt / 3050)
        dv = force / mass * dt * math.cos(theta)
        lateral = force / mass * dt * math.sin(theta)
        self.x += (self.vx+.5*lateral)*dt
        self.vx += lateral
        self.h += (self.v + .5 * (dv - 1.62 * dt)) * dt
        self.v += dv - 1.62 * dt
        # PIPA do LM: 1 cm/s por pulso. A gravidade não é força específica.
        self.residual += dv * 100
        n = int(self.residual)
        self.residual -= n
        self.count += n
        self.side_residual += lateral*100
        side = int(self.side_residual)
        self.side_residual -= side
        # Navigation de treino: integração dos impulsos no referencial lunar.
        # O radar limita a deriva de altitude; sem radar, continua por inércia.
        delta_v = n*.01 - 1.62*dt
        self.nav_h += (self.nav_v+.5*delta_v)*dt
        self.nav_v += delta_v
        self.nav_vx += side*.01
        if self.radar:
            unit = .3048*1.079*math.cos(theta)
            self.nav_h += (round(self.h/unit)*unit-self.nav_h)*min(1,dt*2)
        output += packet(0o237,0)*n + packet(0o240,2 if side<0 else 0)*abs(side)
        if self.h <= 0:
            safe = abs(self.v)<=2 and abs(self.vx)<=1 and abs(self.angle)<=10
            self.state = "POUSO SUAVE" if safe else "IMPACTO"
            self.h = self.power = 0
            self.nav_h = 0
            self.running = False
        elif self.state=="ABORTANDO" and self.v>=3:
            self.state="ABORTADO"
            self.power=0
            self.running=False
        elif self.phase=="P63" and self.h<=280:
            self.select("P64",panel)
        elif self.phase=="P64" and self.h<=60:
            self.select("P66",panel)
        if self.phase!="P00":
            self.telemetry += dt
            self.sample += dt
            guide = self.mode=="ROD" and self.sample>=1-1e-8 and self.state=="DESCIDA"
            if guide:
                self.sent += 1
                self.sample -= 1
            if guide or self.telemetry>=.2 or self.state not in ("DESCIDA","ABORTANDO"):
                output += self.sensors(guide)
                self.telemetry = 0.
        return output + self.flush()


W, H = 1660, 806
WHITE, MUTED, GREEN, GOLD = "#e6e9e7", "#95a7b3", "#82ffc1", "#ffbe62"
INK, EDGE = "#10161d", "#38434f"
box, line, poly, circle = pg.draw.rect, pg.draw.line, pg.draw.polygon, pg.draw.circle


@lru_cache(None)
def font(size, mono):
    return pg.font.SysFont("consolas" if mono else "segoeui", size, bold=True)


def text(s, value, xy, size=15, color=WHITE, align="center", mono=False):
    im = font(size, mono).render(str(value), True, color)
    s.blit(im, im.get_rect(**{align: xy}))


def button(s, rect, name, active=False):
    x, y, w, h = rect
    hover = rect.collidepoint(logical(pg.mouse.get_pos()))
    box(s, "#090e12", rect.move(0, 4), border_radius=6)
    box(s, GOLD if active else ("#536372" if hover else "#35414c"), rect, border_radius=5)
    box(s, "#ffc985" if active else "#62707b", rect, 1, 5)
    text(s, name, rect.center, 23 if len(name) == 1 else 14, INK if active else WHITE)


def segment(s, x, y, digit):
    bits = (119, 36, 93, 109, 46, 107, 123, 37, 127, 111)
    mask = bits[int(digit)] if digit.isdigit() else 0
    for i, (a, b, vertical) in enumerate(((2, 0, 0), (0, 2, 1), (18, 2, 1),
                                          (2, 17, 0), (0, 19, 1), (18, 19, 1), (2, 34, 0))):
        line(s, GREEN if mask & (1 << i) else "#11271f", (x+a, y+b),
             (x+a+(0 if vertical else 14), y+b+(13 if vertical else 0)), 4)


def draw_panel(s, p, pressed, phase):
    box(s, "#515e69", (24, 83, 502, 650), border_radius=14)
    box(s, "#79838a", (24, 83, 502, 650), 2, 14)
    for x in (42, 508):
        for y in (102, 714):
            circle(s, "#28313a", (x,y), 7)
            line(s, "#85919a", (x-3,y+3), (x+3,y-3), 2)
    text(s, "DSKY    /    DISPLAY & KEYBOARD", (275, 106), 15)
    box(s, "#182128", (45, 134, 207, 333), border_radius=8)
    for i, (name, on) in enumerate(p.lights().items()):
        r = pg.Rect(53 + (i//6)*97, 143+(i%6)*52, 94, 48)
        box(s, (WHITE if i < 5 else GOLD) if on else "#303a40", r, border_radius=3)
        text(s, name, r.center, 13, INK if on else "#99a5ac")
    box(s, "#06130f", (265, 134, 239, 333), border_radius=8)
    off = p.ch163 & 512
    # Never cover a program or lamp test actually driven by Luminary.
    show_phase = p.training_v37 and not off and p.digits[:2] == [" ", " "]
    if show_phase:
        text(s, "SIM", (391,189), 13, GOLD, mono=True)
    text(s, "COMP", (320, 168), 17, GREEN if p.ch11 & 2 else "#365748")
    text(s, "ACTY", (320, 191), 17, GREEN if p.ch11 & 2 else "#365748")
    for j, (label, x, y) in enumerate((("PROG", 449, 154), ("VERB", 320, 226), ("NOUN", 449, 226))):
        box(s, GREEN if not off else EDGE, (x-35, y-10, 70, 19), border_radius=2)
        text(s, label, (x,y-1), 14, INK)
        for k in range(2):
            d = " " if off or (j and p.ch163 & 32) else p.digits[2*j+k]
            if j==0 and show_phase:
                d = phase[k+1]
            segment(s, x-26+32*k, y+18, d)
    for j in range(3):
        y = 301 + 55*j
        line(s, "#477c64", (279,y-10), (490,y-10))
        text(s, f"R{j+1}", (291,y+17), 14, "#68a58a", mono=True)
        plus, minus = p.sign[2*j:2*j+2]
        if not off and (plus or minus):
            line(s, GREEN, (309,y+17), (325,y+17), 3)
            if plus:
                line(s, GREEN, (317,y+9), (317,y+25), 3)
        for k in range(5):
            segment(s, 340+k*32, y, " " if off else p.digits[6+j*5+k])
    for name, rect in BUTTONS.items():
        button(s, rect, name, name in pressed)
    text(s, "V37 ENTR XX ENTR   •   " + ("TREINO" if p.training_v37 else "ROM") + "   •   F3",
         (275,695),16,WHITE,mono=True)
    text(s, "Reinicia cenário: 00  63  64  66  67" if p.training_v37 else "Seleção original do Luminary",
         (275,716),14,WHITE)


BUTTONS = {}
for col, names in enumerate((("VERB","NOUN"), ("+","-","0"), ("7","4","1"),
                             ("8","5","2"), ("9","6","3"), ("CLR","PRO","KEY REL"),
                             ("ENTR","RSET"))):
    for row, key in enumerate(names):
        BUTTONS[key] = pg.Rect(46+66*col, 490+64*row+(32 if len(names)==2 else 0), 60, 56)


def landscape():
    rng = random.Random(1969)
    s = pg.Surface((660, 420))
    s.fill("#080e18")
    for _ in range(220):
        circle(s, rng.choice(("#465868", "#acbcc9", "#283849")),
               (rng.randrange(660), rng.randrange(320)), rng.choice((1,1,1,2)))
    circle(s, "#83acc5", (541, 78), 30)
    circle(s, "#40759b", (541, 78), 28)
    for _ in range(35):
        x, y = rng.randrange(-24, 24), rng.randrange(-24, 24)
        if x*x+y*y < 460:
            pg.draw.ellipse(s, "#bbd2da", (535+x, 76+y, rng.randrange(5,15), 4))
    circle(s, "#0d1623", (553, 85), 27)
    for base, col in ((292,"#384555"),(326,"#586472"),(366,"#84909a")):
        ridge = [(x, base+int(14*math.sin(x/51+base)+7*math.cos(x/19))+rng.randrange(-4,5))
                 for x in range(0, 665, 4)]
        if base == 366:
            ridge = [(x, 365 if 210 < x < 450 else max(347, y)) for x,y in ridge]
        poly(s, col, ridge+[(660,420),(0,420)])
        for x,y in ridge:
            line(s, "#9ba4ac", (x,y), (x-6,y+rng.randrange(2,12)))
    for _ in range(95):
        x,y,w = rng.randrange(660),rng.randrange(377,420),rng.randrange(2,44)
        pg.draw.ellipse(s, "#b1bac1", (x,y,w,w//5+2))
        pg.draw.ellipse(s, "#485462", (x,y,w,w//5))
    return s


def eagle(s, x, y, power, t):
    def shape(color, pts):
        poly(s, color, [(x+a,y+b) for a,b in pts])
    if power:
        length = int(18+power*64+4*math.sin(65*t))
        for w,l,color in ((13,length,"#dd7737"), (8,length*.75,"#ffd37e"), (5,length*.43,"#fff9dc")):
            shape(color, [(-6,18),(-w,27),(0,22+l),(w,27),(6,18)])
    for side in (-1, 1):
        for a,b in ((24,-6),(12,14)):
            line(s, "#e5d5ac", (x+side*a,y+b), (x+side*43,y+37), 3)
        line(s, GOLD, (x+side*35,y+37), (x+side*51,y+37), 4)
    shape("#919da8", [(-7,10),(7,10),(11,22),(-11,22)])
    box(s, "#ba792b", (x-28,y-6,56,22))
    for i in (-27,-9,9):
        shape("#f7c76c", [(i,-5),(i+16,-5),(i+6,11),(i,14)])
        line(s, "#604737", (x+i,y-6),(x+i,y+15),2)
    shape("#dce1e4", [(-24,-7),(-28,-22),(-14,-38),(12,-38),(27,-21),(22,-7)])
    shape("#8898a6", [(12,-37),(27,-21),(22,-7),(5,-7)])
    for sign in (-1,1):
        shape("#172635", [(sign*4,-30),(sign*17,-27),(sign*5,-17)])
        box(s, "#c3cbd0", (x+sign*28-5,y-21,10,13))
    line(s, WHITE, (x-13,y-36), (x-18,y-50), 2)
    pg.draw.ellipse(s, WHITE, (x-27,y-54,17,7))


CONTROLS = {name: pg.Rect(554+134*i, 660, 123, 44)
            for i,name in enumerate(("LOCAL", "MANUAL", "AGC", "INICIAR", "NOVO VOO"))}
TRAINING = {name: pg.Rect(554+224*i, 660, 212, 44)
            for i,name in enumerate(("MONITOR", "INICIAR", "NOVO VOO"))}
SCENE_KEYS = {name:pg.Rect(554+i*134,15,123,39) for i,name in enumerate(SCENARIOS)}
ROWS = (("GUIDANCE", "PGNS", "AGS", "PGNS"),
        ("MODE", "AUTO", "HOLD", "HOLD"),
        ("THROTTLE", "AUTO", "MAN", None),
        ("ENGINE", "ARM", "OFF", "ARM"),
        ("LANDING RADAR", "ON", "OFF", "RADAR"))
SWITCHES = {(i,j):pg.Rect(1410+j*104,143+i*56,96,40)
            for i in range(len(ROWS)) for j in range(2)}
SWITCHES.update({"MAIS":pg.Rect(1347,465,184,41),"MENOS":pg.Rect(1347,518,184,41),
                 "START":pg.Rect(1267,591,166,46),"STOP":pg.Rect(1445,591,166,46),
                 "ABORT":pg.Rect(1347,661,184,47)})


def switch_action(f, key):
    """Comando e seleção atual. Clicar na posição já selecionada mantém o estado."""
    if f.phase=="P00":
        return None, False
    available = f.state in ("PRONTO","DESCIDA")
    if isinstance(key,tuple):
        i,j = key
        selected = (f.pgns,not f.hold,f.mode!="MANUAL",f.armed,f.radar)[i] == (j==0)
        action = ROWS[i][3]
        if i==2:
            action = "MANUAL" if j else "ROD"
            if not j and not (f.running and f.pgns):
                available = False
        return (action if available and not selected else None), selected
    enabled = {"MAIS":f.mode=="ROD","MENOS":f.mode=="ROD",
               "START":f.armed and not f.running and f.fuel>0,
               "STOP":f.running,"ABORT":f.state=="DESCIDA"}[key]
    return (key if available and enabled else None),False


def draw_console(s, f):
    for name,r in SCENE_KEYS.items():
        button(s,r,name,name==f.phase)
    box(s,"#515e69",(1242,83,394,650),border_radius=14)
    box(s,"#79838a",(1242,83,394,650),2,14)
    for x in (1260,1618):
        for y in (102,714):
            circle(s,"#28313a",(x,y),7)
            line(s,"#85919a",(x-3,y+3),(x+3,y-3),2)
    text(s,"LUNAR MODULE CONTROL",(1439,107),18)
    box(s,"#202b34",(1257,130,364,286),border_radius=7)
    for i,(title,*_) in enumerate(ROWS):
        text(s,title,(1270,163+i*56),15,WHITE,"midleft")
    text(s,"RATE OF DESCENT",(1439,441),16)
    line(s,"#8997a2",(1267,576),(1611,576))
    labels={"MAIS":"+1 FT/S","MENOS":"-1 FT/S","START":"ENGINE START",
            "STOP":"ENGINE STOP","ABORT":"ABORT"}
    for key,r in SWITCHES.items():
        action,on=switch_action(f,key)
        label=ROWS[key[0]][1+key[1]] if isinstance(key,tuple) else labels[key]
        if key=="ABORT":
            box(s,"#c94d40" if action else "#763d39",r,border_radius=5)
            box(s,"#ff9a85" if action else "#98615a",r,2,5)
            text(s,label,r.center,17,WHITE if action else "#dac0bc")
        elif action or on:
            button(s,r,label,on)
        else:
            box(s,"#29343e",r,border_radius=5)
            text(s,label,r.center,14,MUTED)
    line(s,EDGE,(24,750),(W-24,750))
    hint = "← →  inclinar em HOLD    •    AUTO freia o movimento lateral    •    V16 N60 monitora o pouso no DSKY"
    if f.phase=="P00":
        hint="P00  /  Painel clássico    •    Selecione P63, P64, P66 ou P67 no topo para ativar o LUNAR MODULE CONTROL."
    else:
        lr = f"LR {f.h/math.cos(math.radians(f.angle)):.1f} m" if f.radar else "LR OFF"
        text(s,f"{f.angle:+.1f}°   VX {f.vx:+.2f} m/s   X {f.x:+.1f} m   {lr}",
             (W-24,776),16,GREEN,"midright",True)
    if f.state=="FALHA P66":
        hint="Sem resposta do módulo P66. Recompile com bash build.sh e reinicie o simulador."
    elif f.state not in ("DESCIDA","PRONTO"):
        hint="F2 reinicia o cenário   •   Pouso: até 2 m/s na vertical, 1 m/s na lateral e 10° de inclinação"
    elif not f.running:
        hint="Motor desligado. Selecione ARM, pressione ENGINE START e escolha THROTTLE AUTO para voltar ao Luminary."
    elif not f.pgns:
        hint="AGS: reserva manual simplificada   •   Selecione PGNS e THROTTLE AUTO para voltar ao Luminary."
    text(s,hint,(24,776),16,MUTED,"midleft")


def draw_flight(s, sky, f, p, t):
    text(s, "EAGLE   /   DESCIDA LUNAR", (554,102), 20, WHITE, "midleft")
    text(s, f"T+ {int(f.elapsed)//60:02}:{int(f.elapsed)%60:02}", (1214,102), 20, GOLD, "midright", True)
    for i,(label,val,unit) in enumerate((("ALTITUDE",f"{f.h:.1f}","m"),
                                         ("VEL. VERTICAL",f"{f.v:+.2f}","m/s"),
                                         ("COMBUSTÍVEL",f"{f.fuel:.0f}","kg"),
                                         ("EMPUXO",f"{f.power*100:.1f}","%"))):
        x=554+i*167
        text(s,label,(x,143),14,MUTED,"midleft")
        text(s,f"{val} {unit}",(x,173),23,GOLD if i==2 else WHITE,"midleft",True)
    s.blit(sky,(554,201))
    s.set_clip((554,201,660,420))
    y = 528-int(219*min(1, f.h/f.scale)**.65)
    for i in range(13):
        h=528-int(219*(i/12)**.65)
        line(s, MUTED, (579,h), (594 if i%3==0 else 586,h))
        if i%3==0:
            text(s, round(f.scale*i/12), (603,h), 14, WHITE, "midleft", True)
    line(s,GOLD,(568,y),(595,y),3)
    x=884+int(214*math.tanh(f.x/55))
    for i in range(0, int(f.power*22)):
        a = (t*1.7+i*.173)%1
        if f.h < 16:
            circle(s, "#d4d4c9", (x+int((-1)**i*a*120),564-int(10*math.sin(a*3))),2)
    ship=pg.Surface((220,220),pg.SRCALPHA)
    eagle(ship,110,110,f.power,t)
    ship=pg.transform.rotate(ship,-f.angle)
    s.blit(ship,ship.get_rect(center=(x,y)))
    box(s, INK,(734,215,300,32),border_radius=5)
    text(s, f"{f.phase}  /  {f.mode}  /  {f.state}", (884,231), 16,
         "#ff876b" if f.state in ("IMPACTO","FALHA P66") else GREEN)
    s.set_clip(None)
    text(s, f"PIPA X   {int(f.count):06} pulsos", (555,639), 16, MUTED, "midleft", True)
    engine = "ON" if p.engine else "OFF"
    status = f"AGC   MOTOR {engine}   DPS {p.demand:04d}"
    if f.mode=="ROD":
        status = f"RODCOMP  {p.samples:03}   DPS {p.demand:04d}"
    elif f.phase!="P00":
        status = "MOTOR   " + ("ON" if f.running else "OFF")
    text(s,status,(1214,639),16,GREEN,"midright",True)
    for name,r in (CONTROLS if f.phase=="P00" else TRAINING).items():
        label = "EM VOO" if f.state=="DESCIDA" else "FIM" if f.state!="PRONTO" else name
        button(s,r,{"INICIAR":label,"MONITOR":"V16 N60"}.get(name,name),name==f.mode)
    actual = f"{p.rod:+.2f}" if p.rod is not None else "..."
    hint = {"LOCAL":"Piloto automático local   •   Espaço inicia   •   F2 reinicia o voo e o AGC",
             "MANUAL":f"Setas ↑ ↓ ajustam a potência: {f.manual:.0%}   •   Pouso seguro até 2 m/s",
             "ROD":f"↑ ↓   Meta {f.request:+.2f} m/s   •   Luminary {actual} m/s   •   Espaço inicia",
             "RESGATE":"Aborto de treino   •   Empuxo máximo até recuperar a subida",
             "AGC":"Somente comandos do Luminary   •   Sem ignição, o Eagle cai em queda livre"}[f.mode]
    text(s,hint,(884,729),15,MUTED)
    draw_console(s,f)


def viewport():
    window = pg.display.get_surface()
    return pg.Rect(0,0,W,H).fit(window.get_rect())


def logical(pos):
    area = viewport()
    return (pos[0]-area.x)*W//area.w, (pos[1]-area.y)*H//area.h


def run(s, sky, sock, scenario="P00"):
    panel, flight = Panel(), Flight(scenario)
    if scenario!="P00":
        flight.sync(panel)
    sequence = []
    next_key = 0.
    ready = time.monotonic()+.8
    clock = pg.time.Clock()
    held = {}
    aliases = {"v":"VERB","n":"NOUN","c":"CLR","p":"PRO","k":"KEY REL",
               "e":"ENTR","r":"RSET","\r":"ENTR","\b":"CLR"}
    while True:
        dt = clamp(clock.tick(60)/1000,.0001,.1)
        panel.read(sock)
        if panel.program is not None:
            return panel.program
        for event in pg.event.get():
            if event.type == pg.QUIT:
                return False
            if event.type == pg.WINDOWFOCUSLOST:
                if "PRO" in held.values():
                    sock.sendall(masked(0o32, 0o20000, 0o20000))
                held.clear()
            mouse = event.type in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP)
            if mouse and event.button != 1:
                continue
            if event.type in (pg.KEYUP, pg.MOUSEBUTTONUP):
                if held.pop("mouse" if mouse else event.key, None) == "PRO" and "PRO" not in held.values():
                    sock.sendall(masked(0o32, 0o20000, 0o20000))
            if event.type not in (pg.KEYDOWN, pg.MOUSEBUTTONDOWN):
                continue
            if mouse:
                controls = CONTROLS if flight.phase=="P00" else {**TRAINING, **SWITCHES}
                pos = logical(event.pos)
                key = next((k for k,r in {**BUTTONS, **controls, **SCENE_KEYS}.items() if r.collidepoint(pos)), "")
                if key in SWITCHES:
                    key,_ = switch_action(flight,key)
            else:
                if event.key == pg.K_ESCAPE:
                    return False
                if event.key == pg.K_F3:
                    panel.training_v37 = not panel.training_v37
                    continue
                key = {pg.K_F2:"NOVO VOO", pg.K_SPACE:"INICIAR", pg.K_KP_ENTER:"ENTR",
                       pg.K_UP:"MAIS",pg.K_DOWN:"MENOS"}.get(
                    event.key, aliases.get(event.unicode.lower(), event.unicode))
            if key in BUTTONS:
                held["mouse" if mouse else event.key] = key
                if key=="PRO":
                    sock.sendall(masked(0o32, 0o20000, 0))
                else:
                    # PINBALL handles one key interrupt at a time. Preserve
                    # rapid clicks, including repeated digits such as 66.
                    sequence.append(key)
                    next_key=max(next_key,ready)
            elif key == "NOVO VOO":
                return scenario
            elif key in SCENARIOS:
                return key
            elif key=="MONITOR" and not sequence:
                sequence=["VERB","1","6","NOUN","6","0","ENTR"]
                next_key=max(ready,time.monotonic())
            elif key:
                flight.command(key,panel)
        if sequence and time.monotonic()>=next_key:
            sock.sendall(masked(0o15,31,KEYS[sequence.pop(0)]))
            next_key=time.monotonic()+.14
        keys = pg.key.get_pressed()
        if flight.hold and flight.state in ("DESCIDA","PRONTO"):
            flight.angle=clamp(flight.angle+dt*16*(keys[pg.K_RIGHT]-keys[pg.K_LEFT]),-25,25)
        if flight.mode == "MANUAL":
            flight.manual = clamp(flight.manual + .25*dt*(keys[pg.K_UP]-keys[pg.K_DOWN]))
        steps = max(1, math.ceil(dt/.02))
        pulses = b"".join(flight.step(dt/steps, panel) for _ in range(steps))
        if pulses:
            sock.sendall(pulses)
        s.fill(INK)
        text(s,"APOLLO 11", (26,35), 28, WHITE, "midleft")
        text(s,"LM-5   /   EAGLE", (210,37), 17, GOLD, "midleft", True)
        circle(s,GREEN,(1299,37),5)
        text(s,"yaAGC   •   TCP 19697   /   LUMINARY 099", (W-24,37),15,GREEN,"midright",True)
        line(s,EDGE,(24,66),(W-24,66))
        draw_panel(s, panel, held.values(), flight.phase)
        draw_flight(s, sky, flight, panel, pg.time.get_ticks()/1000)
        window = pg.display.get_surface()
        area = viewport()
        window.fill(INK)
        window.blit(s if area.size==(W,H) else pg.transform.smoothscale(s,area.size),area)
        pg.display.flip()


def main():
    pg.display.init()
    pg.font.init()
    try:
        width,height = pg.display.get_desktop_sizes()[0]
        scale=min(1.,width*.96/W,height*.87/H)
        pg.display.set_mode((int(W*scale),int(H*scale)),pg.RESIZABLE)
        s = pg.Surface((W,H))
        pg.display.set_caption("Apollo 11  |  Eagle • Luminary 099")
        sky = landscape()
        scenario="P66"
        while scenario:
            with emulator() as sock:
                scenario=run(s, sky, sock, scenario)
    finally:
        pg.quit()


if __name__ == "__main__":
    main()
