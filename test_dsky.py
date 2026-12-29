"""Exercita V37 na interface Pygame e no yaAGC, sem abrir uma janela."""
import os
os.environ["SDL_VIDEODRIVER"] = "dummy"
import apollo_sim as sim

pg = sim.pg


def press(name, mouse):
    if mouse:
        r = sim.BUTTONS[name]
        area = sim.viewport()
        pos = (area.x+r.centerx*area.w//sim.W, area.y+r.centery*area.h//sim.H)
        for event in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
            pg.event.post(pg.event.Event(event, button=1, pos=pos))
    else:
        char = {"VERB":"v", "ENTR":"\r"}.get(name, name)
        pg.event.post(pg.event.Event(pg.KEYDOWN,key=ord(char),unicode=char))
        pg.event.post(pg.event.Event(pg.KEYUP,key=ord(char)))


def exercise(canvas, sky, code, mouse, native=False, confirm=True):
    with sim.emulator() as sock:
        pg.event.clear()
        if native:
            pg.event.post(pg.event.Event(pg.KEYDOWN,key=pg.K_F3,unicode=""))
        for name in ("VERB","3","7","ENTR",*code):
            press(name, mouse)
        if confirm:
            press("ENTR", mouse)
        pg.time.set_timer(pg.QUIT, 2900, loops=1)
        result = sim.run(canvas,sky,sock,"P00" if code!="00" else "P66")
        pg.time.set_timer(pg.QUIT, 0)
        expected = "P"+code if confirm and not native and "P"+code in sim.SCENARIOS else False
        print("Mouse" if mouse else "Teclado",code,"ROM" if native else "Treino",result)
        assert result == expected, (result,expected)


if __name__=="__main__":
    pg.display.init()
    pg.font.init()
    try:
        pg.display.set_mode((1280,720))
        canvas, sky = pg.Surface((sim.W,sim.H)), sim.landscape()
        for i,phase in enumerate(sim.SCENARIOS):
            exercise(canvas,sky,phase[1:],bool(i%2))
        exercise(canvas,sky,"66",False)
        exercise(canvas,sky,"66",True,native=True)
        exercise(canvas,sky,"64",False,confirm=False)
        exercise(canvas,sky,"99",True)
    finally:
        pg.quit()
