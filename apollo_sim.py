"""Apollo 11 • DSKY e descida vertical do Eagle. Execute: python3.12 apollo_sim.py

O modo LOCAL usa um controlador de velocidade em Python. AGC obedece ao
Luminary, que precisa de inicialização e dados de missão para guiar um pouso.
O radar não é emulado: RequestRadarData em SocketAPI.c é um stub. Assume-se
plataforma alinhada com +X para cima e mede-se força específica pelo PIPAX.
"""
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
        if probe.connect_ex(ADDR) == 0:
            raise RuntimeError("Porta 19697 ocupada. Feche a outra instância do yaAGC.")
    # Cada voo tem seu próprio diretório para os dumps periódicos do yaAGC.
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.Popen([str(exe), "--nodebug", f"--exec={rom}"], cwd=tmp,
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
        elif ch == 0o164:  # Extensão local de SocketAPI.c; complemento de um.
            delta = v - 32767 if v & 16384 else v
            self.demand = clamp(self.demand + delta, 0, 3841)

    def lights(self):
        a, b, c = self.lamps, self.ch11, self.ch163
        return {"UPLINK ACTY": b & 4, "NO ATT": a & 8, "STBY": c & 256,
                "KEY REL": c & 16, "OPR ERR": c & 64, "TEMP": c & 8,
                "GIMBAL LOCK": a & 32, "PROG": a & 256, "RESTART": c & 128,
                "TRACKER": a & 128, "ALT": a & 16, "VEL": a & 4}


class Flight:
    def __init__(self):
        self.h, self.v, self.fuel = 180., -6., 850.
        self.mode, self.state = "LOCAL", "PRONTO"
        self.power = self.elapsed = self.residual = self.count = 0
        self.manual = .31

    def step(self, dt, panel):
        if self.state != "DESCIDA":
            return b""
        self.elapsed += dt
        mass = 7200 + self.fuel
        # FMAXPOS = 3467 pulsos; FRATE = 32 pulsos/centissegundo.
        if self.mode == "AGC":
            target = clamp(panel.demand / 3467, .1, 1) if panel.engine else 0
        elif self.mode == "MANUAL":
            target = self.manual
        else:
            ref = -min(6, math.sqrt(.64 + .36 * self.h))
            target = clamp((1.62 + .95 * (ref - self.v)) * mass / 43455)
        self.power += clamp(target - self.power, -dt * .923, dt * .923)
        if self.mode == "AGC" and not panel.engine:
            self.power = 0
        force = min(43455 * self.power, self.fuel * 3050 / dt)
        self.power = force / 43455
        self.fuel = max(0, self.fuel - force * dt / 3050)
        dv = force / mass * dt
        self.h += (self.v + .5 * (dv - 1.62 * dt)) * dt
        self.v += dv - 1.62 * dt
        # PIPA do LM: 1 cm/s por pulso. A gravidade não é força específica.
        self.residual += dv * 100
        n = int(self.residual)
        self.residual -= n
        self.count += n
        if self.h <= 0:
            self.state = "POUSO SUAVE" if abs(self.v) <= 2 else "IMPACTO"
            self.h = self.power = 0
        return packet(0x80 | 0o37, 0) * n


W, H = 1240, 760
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
    hover = rect.collidepoint(pg.mouse.get_pos())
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


def draw_panel(s, p, pressed):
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
    text(s, "COMP", (320, 168), 17, GREEN if p.ch11 & 2 else "#365748")
    text(s, "ACTY", (320, 191), 17, GREEN if p.ch11 & 2 else "#365748")
    for j, (label, x, y) in enumerate((("PROG", 449, 154), ("VERB", 320, 226), ("NOUN", 449, 226))):
        box(s, GREEN if not off else EDGE, (x-35, y-10, 70, 19), border_radius=2)
        text(s, label, (x,y-1), 14, INK)
        for k in range(2):
            d = " " if off or (j and p.ch163 & 32) else p.digits[2*j+k]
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
    text(s, "TESTE DE LUZES     VERB   3   5   ENTR", (275, 705), 15, WHITE, mono=True)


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
    y = 528-int(235*min(1, f.h/180)**.65)
    for i in range(0,181,15):
        h=528-int(235*(i/180)**.65)
        line(s, MUTED, (579,h), (594 if i%45==0 else 586,h))
        if i%45==0:
            text(s, i, (603,h), 14, WHITE, "midleft", True)
    line(s,GOLD,(568,y),(595,y),3)
    for i in range(0, int(f.power*22)):
        a = (t*1.7+i*.173)%1
        if f.h < 16:
            circle(s, "#d4d4c9", (884+int((-1)**i*a*120),564-int(10*math.sin(a*3))),2)
    eagle(s,884,y,f.power,t)
    box(s, INK,(773,215,222,32),border_radius=5)
    text(s, f"{f.mode}  /  {f.state}", (884,231), 16, "#ff876b" if f.state=="IMPACTO" else GREEN)
    s.set_clip(None)
    text(s, f"PIPA X   {int(f.count):06} pulsos", (555,639), 16, MUTED, "midleft", True)
    engine = "ON" if p.engine else "OFF"
    text(s, f"AGC   MOTOR {engine}   DPS {p.demand:04d}", (1214,639), 16, GREEN if p.engine else MUTED, "midright", True)
    for name,r in CONTROLS.items():
        label = "EM VOO" if f.state=="DESCIDA" else "FIM" if f.state!="PRONTO" else name
        button(s,r,label if name=="INICIAR" else name,name==f.mode)
    hint = {"LOCAL":"Piloto automático local   •   Espaço inicia   •   F2 reinicia o voo e o AGC",
            "MANUAL":f"Setas ↑ ↓ ajustam a potência: {f.manual:.0%}   •   Pouso seguro até 2 m/s",
            "AGC":"Somente comandos do Luminary   •   Sem ignição, o Eagle cai em queda livre"}[f.mode]
    text(s,hint,(884,729),15,MUTED)


def run(s, sky, sock):
    panel, flight = Panel(), Flight()
    clock = pg.time.Clock()
    held = {}
    aliases = {"v":"VERB","n":"NOUN","c":"CLR","p":"PRO","k":"KEY REL",
               "e":"ENTR","r":"RSET","\r":"ENTR","\b":"CLR"}
    while True:
        dt = max(.0001, clock.tick(60)/1000)
        panel.read(sock)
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
                key = next((k for k,r in {**BUTTONS, **CONTROLS}.items() if r.collidepoint(event.pos)), "")
            else:
                if event.key == pg.K_ESCAPE:
                    return False
                key = {pg.K_F2:"NOVO VOO", pg.K_SPACE:"INICIAR", pg.K_KP_ENTER:"ENTR"}.get(
                    event.key, aliases.get(event.unicode.lower(), event.unicode))
            if key in BUTTONS:
                held["mouse" if mouse else event.key] = key
                sock.sendall(masked(0o32, 0o20000, 0) if key=="PRO" else masked(0o15,31,KEYS[key]))
            elif key == "NOVO VOO":
                return True
            elif key == "INICIAR" and flight.state == "PRONTO":
                flight.state = "DESCIDA"
            elif key in ("LOCAL","MANUAL","AGC"):
                if key=="MANUAL" and flight.state=="DESCIDA":
                    flight.manual = flight.power
                flight.mode = key
                sock.sendall(masked(0o30, 0o24, 0 if key=="AGC" else 0o24))
        keys = pg.key.get_pressed()
        if flight.mode == "MANUAL":
            flight.manual = clamp(flight.manual + .25*dt*(keys[pg.K_UP]-keys[pg.K_DOWN]))
        steps = max(1, math.ceil(dt/.02))
        pulses = b"".join(flight.step(dt/steps, panel) for _ in range(steps))
        if pulses:
            sock.sendall(pulses)
        s.fill(INK)
        text(s,"APOLLO 11", (26,35), 28, WHITE, "midleft")
        text(s,"LM-5   /   EAGLE", (210,37), 17, GOLD, "midleft", True)
        circle(s,GREEN,(877,37),5)
        text(s,"yaAGC   •   TCP 19697   /   LUMINARY 099", (1214,37),15,GREEN,"midright",True)
        line(s,EDGE,(24,66),(1215,66))
        draw_panel(s, panel, held.values())
        draw_flight(s, sky, flight, panel, pg.time.get_ticks()/1000)
        pg.display.flip()


def main():
    pg.display.init()
    pg.font.init()
    try:
        s = pg.display.set_mode((W,H), pg.SCALED | pg.RESIZABLE)
        pg.display.set_caption("Apollo 11  |  Eagle • Luminary 099")
        sky = landscape()
        while True:
            with emulator() as sock:
                if not run(s, sky, sock):
                    break
    finally:
        pg.quit()


if __name__ == "__main__":
    main()
