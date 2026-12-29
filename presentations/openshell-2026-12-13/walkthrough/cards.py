import os
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

root = Path.cwd()
brand = Path(__file__).resolve().parents[3] / "renderer/assets/redhat"
with ZipFile(Path(os.environ["REDHAT_TEMPLATE_ODP"])) as deck:
    (root / "closing.png").write_bytes(
        deck.read("Pictures/100002010000034F000004D8B052F249E2CEEAFA.png")
    )
logo = (brand / "logos/redhat-logo-standard.svg").as_uri()
style = "".join(
    f"@font-face{{font-family:{family};src:url('{(brand / 'fonts' / ('RedHat' + family + '-' + weight + '.woff2')).as_uri()}');font-weight:{n}}}"
    for family in ("Display", "Text", "Mono")
    for weight, n in [("Regular", 400), ("Medium", 500), ("Bold", 700)]
)
style += """
*{box-sizing:border-box}body{margin:0;background:#fff;color:#151515;font:400 26px/1.37 Text,sans-serif;width:1280px;height:720px;overflow:hidden}
main{position:relative;width:100%;height:100%;padding:58px 80px 92px}footer{position:absolute;bottom:0;left:0;right:0;height:74px;display:flex;align-items:center;justify-content:flex-end;padding-right:65px;background:white}footer img{width:149px}
h1,h2,p{margin:0}h1,h2{font-family:Display;font-weight:500;letter-spacing:-.035em;line-height:1.05}h1{font-size:82px}h2{font-size:62px}.eyebrow{font:500 23px Display; margin:0 0 20px}.sub{font:400 32px/1.35 Text}.title{background:#e00;color:white;display:flex;flex-direction:column;justify-content:center}.title h1{max-width:950px}.title .sub{margin-top:26px}
.details{width:100%}.details h2{max-width:1090px}.boxes{display:flex;gap:25px;margin-top:58px}.box{flex:1;padding:22px 18px 12px 0;border-top:4px solid #ee0000}.box strong{font:500 33px/1.12 Display;display:block;margin-bottom:16px}.box span{font:400 23px/1.35 Text;color:#3d3d3d}.flow{display:flex;align-items:center;margin-top:40px}.node{position:relative;width:32%;padding:26px 22px;background:#f3f3f3;border-bottom:4px solid #ee0000}.node strong{display:block;font:500 28px Display}.node small{font:400 20px Text}.arrow{font-size:32px;padding:0 12px;color:#be0000}.footline{margin-top:28px;font-size:23px;color:#535353}
.divider{background:#151515;color:white;display:flex;align-items:center}.divider article{width:64%;padding-right:45px}.divider h1{font-size:73px}.divider .eyebrow{color:#ff7777}.check{width:36%;padding-left:30px;border-left:4px solid #ee0000;font:400 32px/1.3 Text}.check small{display:block;color:#ccc;font-size:20px;margin-bottom:12px}
.close{padding:0;background:white}.spine{width:7.2%;height:100%;background:#151515;position:absolute}.photo{position:absolute;left:7.2%;height:100%;width:29.5%;object-fit:cover}.close article{position:absolute;left:46.5%;top:23%;width:47%}.close h1{color:#e00;font-size:73px}.close h2{margin-top:20px;font-size:43px}.close p{font-size:26px;margin-top:30px;max-width:510px;color:#474747}.close .lockup{position:absolute;right:4.3%;bottom:5.5%;width:166px}
"""


def grid(k, h, items):
    blocks = "".join(
        f'<div class="box"><strong>{a}</strong><span>{b}</span></div>' for a, b in items
    )
    return "details", f'<div class="eyebrow">{k}</div><h2>{h}</h2><div class="boxes">{blocks}</div>'


cards = {
    "title": (
        "title",
        '<div class="eyebrow">OpenShift AI · Runtime infrastructure</div><h1>NVIDIA OpenShell<br>on OpenShift</h1><p class="sub">Where does an AI agent run its tools?</p>',
    ),
    "purpose": grid(
        "Project purpose",
        "A disposable workspace for tool execution",
        [
            ("Request", "A client asks OpenShell for a sandbox."),
            ("Execute", "Commands and intermediate files live in that workspace."),
            ("Retire", "The client removes it when the task is complete."),
        ],
    ),
    "architecture": (
        "details",
        '<div class="eyebrow">Deployment architecture</div><h2>From a request to a running pod</h2><div class="flow"><div class="node"><strong>OpenShell client</strong><small>Authenticated request</small></div><div class="arrow">→</div><div class="node"><strong>Gateway</strong><small>Kubernetes driver</small></div><div class="arrow">→</div><div class="node"><strong>Sandbox pod</strong><small>Task execution</small></div></div><p class="footline">OpenShift exposes pod readiness and removal through its API.</p>',
    ),
    "results": grid(
        "OpenShift AI pilot",
        "What the deployment demonstrated",
        [
            ("Provision", "A sandbox became a ready OpenShift pod."),
            ("Execute", "A non-root process saved a result and read it back."),
            ("Clean up", "Both the sandbox resource and its pod disappeared."),
        ],
    ),
    "qa": (
        "close",
        f'<div class="spine"></div><img class="photo" src="{(root / "closing.png").as_uri()}"><article><h1>Thank you</h1><h2>Q &amp; A</h2><p>Which tool call would you try in a disposable workspace first?</p></article><img class="lockup" src="{logo}">',
    ),
}
for key, n, title, check in [
    (
        "create",
        1,
        "Start a workspace<br>on demand",
        "When is the workspace ready to accept a task?",
    ),
    (
        "task",
        2,
        "Run a task and<br>verify its result",
        "Can a second tool call retrieve the first call’s output?",
    ),
    ("retire", 3, "Retire the<br>workspace", "How do we know cleanup finished on the cluster?"),
]:
    cards[key] = (
        "divider",
        f'<article><div class="eyebrow">Use case {n} of 3</div><h1>{title}</h1></article><div class="check"><small>Question to watch for</small>{check}</div>',
    )
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 720})
    for key, (cls, body) in cards.items():
        page_path = root / (key + ".html")
        footer = "" if cls == "close" else f'<footer><img src="{logo}"></footer>'
        page_path.write_text(
            f'<!doctype html><meta charset=utf-8><style>{style}</style><main class="{cls}">{body}{footer}</main>'
        )
        page.goto(page_path.as_uri())
        page.evaluate("document.fonts.ready")
        assert page.locator("img").evaluate_all(
            "(imgs)=>imgs.every(i=>i.complete && i.naturalWidth>0)"
        )
        page.screenshot(path=str(root / (key + ".png")))
        if key in ("architecture", "purpose", "results"):
            for count in (1, 2):
                page.evaluate(
                    """n=>{
                    document.querySelectorAll('.node,.box').forEach((e,i)=>e.style.visibility=i<n?'visible':'hidden');
                    document.querySelectorAll('.arrow').forEach((e,i)=>e.style.visibility=i<n-1?'visible':'hidden');
                    const note=document.querySelector('.footline');
                    if(note)note.style.visibility='hidden';
                }""",
                    count,
                )
                page.screenshot(path=str(root / f"{key}-{count}.png"))
    browser.close()
