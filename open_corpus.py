"""Only download official public reference data on explicit 'fetch'. No account data."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile
from urllib.parse import urlparse

CACHE = Path("data/v24-work")
OUT = Path("data/reference")
TIDB = "408523affb691de67c7adaf16d9f80153a43f783"
GITHUB = "4810584fb4e8cbac9a162cda0bdcad0b35de0dea"
WIX = "d662dc42479c14e202eccd832f8c4b66a035c4cc"
LOCK = Path("benchmarks/sources.json")
LICENSES = {"tidb": "CC BY-SA 3.0", "github": "CC BY 4.0", "gitlab": "CC BY-SA 4.0"}


def fetch(name, url):
    path = CACHE / name
    if not path.exists():
        tmp = path.with_suffix(path.suffix + ".part")
        subprocess.run(
            [
                "curl",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "-fsSL",
                "--retry",
                "2",
                "--max-time",
                "450",
                "-o",
                str(tmp),
                url,
            ],
            check=True,
        )
        tmp.replace(path)
    return path


def cleaned(text):
    text = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", text, flags=re.S)
    text = re.sub(
        r"<!--.*?-->|\{%.*?%\}|\{\{.*?\}\}|!\[.*?\]\(.*?\)", "", text, flags=re.S
    )
    text = re.sub(r"\[([^\]]+)\]\([^\n)]*\)", r"\1", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def entry(source, link, text):
    name = urlparse(link).path.rstrip("/").split("/")[-1].removesuffix(".md")
    key = hashlib.sha256(link.encode()).hexdigest()[:10]
    return dict(
        library=source,
        name=name[:105] + "-" + key + ".md",
        url=link,
        lang="zh" if source == "tidb" else "en",
        license=LICENSES[source],
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        text=text,
    )


def read_web(link):
    from lxml import html

    source = (
        "gitlab"
        if link.startswith("https://handbook.gitlab.com/handbook/")
        else "github"
    )
    if source == "github" and not link.startswith(
        f"https://raw.githubusercontent.com/github/docs/{GITHUB}/content/organizations/"
    ):
        raise ValueError("Unexpected source")
    dest = fetch(hashlib.sha256(link.encode()).hexdigest() + ".web", link)
    if source == "github":
        text = cleaned(dest.read_text())
    else:
        article = html.fromstring(
            dest.read_bytes(), parser=html.HTMLParser(encoding="utf-8")
        )
        nodes = article.xpath('//main//div[contains(@class,"td-content")]')
        if not nodes:
            raise ValueError("Missing handbook text")
        text = "\n".join(
            " ".join(line.text_content().split())
            for line in nodes[0].xpath(".//h1|.//h2|.//h3|.//p|.//li[not(.//li)]")
        )[:12000]
        text = text.strip()
    return entry(source, link, text)


def select_data():
    CACHE.mkdir(parents=True, exist_ok=True)
    pinned = json.loads(LOCK.read_text()) if LOCK.exists() else []
    archive = fetch(
        "tidb.tgz", f"https://codeload.github.com/pingcap/docs-cn/tar.gz/{TIDB}"
    )
    chinese = []
    with tarfile.open(archive) as tar:
        for f in tar:
            path = f.name.partition("/")[2]
            if not (
                f.isfile()
                and f.name.startswith("docs-cn-" + TIDB + "/")
                and path.endswith(".md")
                and 950 <= f.size <= 9500
            ):
                continue
            if path.startswith(
                ("_", ".", "releases/", "README", "CONTRIBUTING", "AGENTS")
            ):
                continue
            text = cleaned(tar.extractfile(f).read().decode("utf-8"))
            if len(re.findall("[一-龥]", text)) < 145:
                continue
            chinese.append(
                entry(
                    "tidb",
                    f"https://github.com/pingcap/docs-cn/blob/{TIDB}/{path}",
                    text,
                )
            )
    chinese.sort(key=lambda a: (len(a["text"]) > 2300, a["url"].count("/"), a["name"]))
    if pinned:
        links = [i["url"] for i in pinned if i["library"] != "tidb"]
        chosen = set(i["url"] for i in pinned if i["library"] == "tidb")
        chinese = [i for i in chinese if i["url"] in chosen]
    else:
        tree = fetch(
            "tree.json",
            f"https://api.github.com/repos/github/docs/git/trees/{GITHUB}?recursive=1",
        )
        links = [
            f"https://raw.githubusercontent.com/github/docs/{GITHUB}/" + i["path"]
            for i in json.loads(tree.read_text())["tree"]
            if i["path"].startswith("content/organizations/")
            and 1650 < i.get("size", 0) < 5200
            and i["path"].endswith(".md")
        ][:39]
        sitemap = fetch("gitlab.info", "https://handbook.gitlab.com/sitemap.xml")
        urls = re.findall(
            r"<loc>(https://handbook.gitlab.com/handbook/[^<]+)</loc>",
            sitemap.read_text(),
        )
        topics = [
            "people-group/general-onboarding",
            "people-policies/leave-of-absence",
            "eta/corporate-it/end-user-services/access-requests/ar-services",
            "people-policies",
            "security/security-and-technology-policies",
            "engineering/workflow",
            "people-group",
            "finance/expenses",
        ]
        urls = sorted(
            (u for u in urls if any("/handbook/" + k + "/" in u for k in topics)),
            key=lambda u: (
                not any(u.endswith("/" + k + "/") for k in topics[:3]),
                len(u),
            ),
        )
        links.extend(urls[:39])
    with ThreadPoolExecutor(3) as pool:
        others = list(pool.map(read_web, links))
    items = chinese[:240]
    for source in ["github", "gitlab"]:
        items.extend(
            [a for a in others if a["library"] == source and len(a["text"]) > 500][:30]
        )
    manifest = [{k: v for k, v in i.items() if k != "text"} for i in items]
    if len(items) != 300 or len(set(i["url"] for i in items)) != 300:
        raise ValueError(f"Only {len(items)} documents")
    if pinned and pinned != manifest:
        raise ValueError(
            "Source drift. Review changes before refreshing the source lock."
        )
    if not pinned:
        LOCK.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    for i in items:
        folder = OUT / i["library"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / i["name"]).write_text(i["text"])
    print(
        "Reference documents:",
        len(items),
        sum(len(i["text"]) for i in items),
        "characters",
    )


def wix():
    CACHE.mkdir(parents=True, exist_ok=True)
    for route in [
        "wix_kb_corpus/wix_kb_corpus.jsonl",
        "wixqa_expertwritten/test.jsonl",
    ]:
        path = fetch(
            route.split("/")[-1],
            f"https://huggingface.co/datasets/Wix/WixQA/resolve/{WIX}/{route}",
        )
        print(
            path.name,
            len(path.read_bytes().splitlines()),
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )


def index(m3):
    from backend.rag.kb import Store, Encoder
    import os

    model = "m3" if m3 else "bge"
    encoder = Encoder("data/" + model)
    rows = json.loads(LOCK.read_text())
    folder = Path(os.getenv("KB_PUBLIC_ROOT", "data/reference-" + model))
    for source in ("github", "gitlab", "tidb"):
        store = Store(
            folder / source,
            encoder,
            collection=source + "_" + model,
            qdrant_url=os.getenv("KB_QDRANT_URL"),
        )
        try:
            for item in rows:
                if item["library"] != source:
                    continue
                raw = (OUT / source / item["name"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != item["sha256"]:
                    raise ValueError(item["name"])
                store.put(item["name"], raw)
            print(source, len(store.visible("member")), "chunks", flush=True)
        finally:
            store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["fetch", "index", "wix"])
    parser.add_argument("--m3", action="store_true")
    args = parser.parse_args()
    if args.action == "fetch":
        select_data()
    elif args.action == "index":
        index(args.m3)
    else:
        wix()
