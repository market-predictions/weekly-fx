"""TEMPORARY probe (removed after the check): the Kansenradar with the real Claude on the latest saved week.
Never touches the saved state: theses go to a scratch state, output to v2/evidence/radar_probe_<date>/. Trial mail to the owner only."""
import json, shutil, tempfile
from pathlib import Path
from v2 import mailer, render as R, run_weekly as RW, thesis as TH

assert mailer.mode() == "trial", "probe only in trial mode"
latest = sorted(Path("v2/evidence").glob("report_*"))[-1]
facts = json.loads((latest / "facts.json").read_text())
d = facts["report_date"]
m, pol, uni = RW.load()
out = Path(f"v2/evidence/radar_probe_{d.replace('-', '')}")
out.mkdir(parents=True, exist_ok=True)
state = Path(tempfile.mkdtemp())
facts["theses"] = TH.run(d, RW.radar_context(m, pol, uni, facts, d), state, out_dir=out)
print("THESES " + json.dumps({k: facts["theses"].get(k) for k in ("source", "new_this_week", "problems", "error")}, ensure_ascii=False))
for f in state.iterdir():
    shutil.copy(f, out / f.name)
c = json.loads((latest / "commentary.json").read_text())
res = R.render(facts, c, out)
print("RENDER " + json.dumps({k: (v["pages"], v["problems"], v.get("warnings")) for k, v in res.items()}))
cards = R.render_cards(facts, out)
(out / "facts.json").write_text(json.dumps(facts, indent=1, ensure_ascii=False))
mailer.deliver(facts, c, {k: Path(v["pdf"]) for k, v in res.items()}, label="PROEF kansenradar", extras=cards)
