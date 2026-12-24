"""Phase 0 harness: run the UNMODIFIED legacy generators headless (Tk stubbed)."""
import sys, types, os, io, contextlib
WARN = []
tk = types.ModuleType('tkinter'); mb = types.ModuleType('tkinter.messagebox'); fd = types.ModuleType('tkinter.filedialog'); ttk = types.ModuleType('tkinter.ttk')
mb.showwarning = lambda title, msg: WARN.append((title, msg))
tk.messagebox = mb; tk.filedialog = fd; tk.ttk = ttk
sys.modules.update({'tkinter': tk, 'tkinter.messagebox': mb, 'tkinter.filedialog': fd, 'tkinter.ttk': ttk})
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase import pdfmetrics
import reportlab.rl_config
reportlab.rl_config.warnOnMissingFontGlyphs = 0
H = os.path.dirname(os.path.abspath(__file__))
for n, f in [('RobotoCondensed','RobotoCondensed-Regular.ttf'),('RobotoCondensedBold','RobotoCondensed-Bold.ttf')]:
    pdfmetrics.registerFont(TTFont(n, os.path.join(H,'fonts',f)))
from calendar_generator import CalendarGenerator
from csju_calendar_generator import CsjuCalendarGenerator
from jcpl_calendar_generator import JcplCalendarGenerator
def run(mode, data, out, year, version, date):
    cfg = lambda n: os.path.join(H,'config',n); dat = os.path.join(H,'competitions',data)
    g = {'ksju': lambda: CalendarGenerator(cfg('config.yaml'), dat),
         'csju': lambda: CsjuCalendarGenerator(cfg('config_csju.yaml'), dat),
         'jcpl': lambda: JcplCalendarGenerator(cfg('config_jcpl.yaml'), dat)}[mode]()
    WARN.clear(); err = None
    with contextlib.redirect_stdout(io.StringIO()):
        try: g.generate_pdf(os.path.join(H,'out',out), year, version=version, date_str=date)
        except Exception as e: err = repr(e)
    return g, list(WARN), err
if __name__ == '__main__':
    for args in [('ksju','competitions26.yaml','ksju_2026.pdf',2026,'v0.9.5','25.03.2026'),
                 ('csju','competitions_csju_2026.yaml','csju_2026.pdf',2026,'v1','18.01.2026'),
                 ('jcpl','competitions26_jcpl.yaml','jcpl_2026.pdf',2026,'v1','18.01.2026')]:
        g, w, e = run(*args)
        print(args[0], 'ERR:', e, '| missing_entries:', [(m['weekend'][0].isoformat(), [x[0] for x in m['events']]) for m in g.missing_entries], '| popups:', [t for t,_ in w])
