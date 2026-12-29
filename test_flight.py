"""Testes com a ROM e o executável locais. Execute: python3.12 test_flight.py"""
import time
from apollo_sim import Flight, Panel, emulator, masked, KEYS, switch_action


def console():
    f, p = Flight("P66"), Panel()
    def click(key):
        command, _ = switch_action(f, key)
        if command:
            f.command(command, p)
    for key in [(1,0),(0,1),(0,0),(2,0),(2,1),(4,1),(4,0),(3,1),(3,0)]:
        click(key)
        assert switch_action(f,key) == (None,True)
    assert not f.hold and not f.running
    click("START")
    click((2,0))
    assert f.running and f.mode=="ROD" and not f.hold
    click("MAIS")
    assert abs(f.request + 1.1952)<.0001
    click("MENOS")
    assert abs(f.request + 1.5)<.0001
    click("STOP")
    assert not f.running and f.armed


def controls():
    f, p = Flight("P66"), Panel()
    f.command("RADAR", p)
    assert not f.radar
    f.command("PGNS", p)
    f.command("ROD", p)
    assert f.mode == "MANUAL" and f.phase == "P67"
    f.command("ARM", p)
    f.command("START", p)
    assert not f.running and f.power == 0
    f.command("ARM", p)
    f.command("START", p)
    f.command("INICIAR", p)
    f.command("ABORT", p)
    for _ in range(600):
        f.step(.01, p)
    assert f.state == "ABORTADO" and f.v >= 3
    f = Flight("P66")
    f.command("INICIAR", p)
    for _ in range(250):
        f.step(.01, p)
    assert f.state == "FALHA P66"  # nunca substitui a ROM por piloto local


def fly(s, phase, commands):
    f, p = Flight(phase), Panel()
    f.sync(p)
    f.command("INICIAR", p)
    phases = {phase}
    for second in range(180):
        if second in commands:
            f.command(commands[second], p)
        data = b"".join(f.step(1/60,p) for _ in range(60))
        s.sendall(data)
        # Avanço acelerado, com tempo para drenar os pacotes do yaAGC.
        time.sleep(.025)
        p.read(s)
        deadline = time.monotonic()+1
        while p.samples < f.sent and time.monotonic() < deadline:
            time.sleep(.005)
            p.read(s)
        assert p.samples == f.sent and not p.failed
        if second in commands:
            assert abs(p.rod-f.request)<.002
        phases.add(f.phase)
        if f.state != "DESCIDA":
            break
    print(phase, f.state, round(f.v, 3), "m/s,", p.samples, "ciclos P66")
    assert f.state=="POUSO SUAVE" and p.samples>=35
    assert abs(f.v-f.request)<.06
    if phase == "P63":
        assert phases == {"P63","P64","P66"}


def check_display(s):
    f, p = Flight("P66"), Panel()
    f.sync(p)
    s.sendall(f.flush())
    for key in ("VERB","1","6","NOUN","6","0","ENTR"):
        s.sendall(masked(0o15,31,KEYS[key]))
        time.sleep(.24)
    time.sleep(.6)
    p.read(s)
    digits = "".join(p.digits)
    print("V16N60", digits)
    assert digits[2:] == "1660000000004900197" and p.sign[3]


if __name__ == "__main__":
    console()
    controls()
    with emulator() as sock:
        time.sleep(.8)
        check_display(sock)
        fly(sock, "P66", {4:"MAIS",6:"MAIS",10:"MENOS"})
        fly(sock, "P63", {})
