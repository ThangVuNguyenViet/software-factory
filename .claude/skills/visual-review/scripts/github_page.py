#!/usr/bin/env python3
"""Put a page on a GitHub issue or pull request, in its Artifacts tab.

  github_page.py owner/repo#12 --name "Proof" page.html        pictures beside the page are put inside it
  github_page.py owner/repo#12 --name "Proof" page.md          text only
  ... --public        needed for a public repository, where anyone can read the page

Running it again with the same name saves a new version. On a pull request the page is tied to its head commit.
It uses GitHub's REST API through `gh`. A cloud thread may send only JSON, at most about 1 MB: pictures go inside the HTML,
shrunk until they fit, and a video goes as a link. GitHub's own `gh pr-artifact --attach` uploads files, so it is refused there.
"""
import argparse, base64, html, io, json, pathlib, re, subprocess, sys, urllib.parse

LIMIT = 1_000_000
PICTURE = re.compile(r"""(<img\b[^>]*?\bsrc=)(["'])(.+?)\2""", re.I | re.S)
WIDTHS = (1600, 1200, 900, 700, 500)


def gh(path, method="GET", **fields):
    cmd = ["gh", "api", "-X", method, path] + (["--input", "-"] if fields else [])
    done = subprocess.run(cmd, input=json.dumps(fields) if fields else None, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"{method} {path} failed, nothing more was written: {done.stderr.strip() or done.stdout.strip()}")
    return json.loads(done.stdout)


def data_uri(path, width):
    from PIL import Image
    with Image.open(path) as image:
        image = image.convert("RGBA")
        if image.width > width:
            image = image.resize((width, round(image.height * width / image.width)))
        out = io.BytesIO()
        image.save(out, "WEBP", quality=80)
    return "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode()


def with_pictures(text, folder):
    """The page with every local picture inside it, at the largest width that fits, and that width."""
    local = {src for _, _, src in PICTURE.findall(text) if not re.match(r"(https?:|data:)", src)}
    files = {src: folder / urllib.parse.unquote(html.unescape(src)) for src in local}
    missing = [src for src, file in files.items() if not file.is_file()]
    if missing:
        sys.exit("nothing published, pictures not found: " + ", ".join(sorted(missing)))
    for width in WIDTHS if files else (0,):
        inside = {src: data_uri(file, width) for src, file in files.items()}
        page = PICTURE.sub(lambda m: f"{m[1]}{m[2]}{inside.get(m[3], m[3])}{m[2]}", text)
        if len(json.dumps(page)) < LIMIT:
            return page, width
    sys.exit(f"nothing published: the page is over {LIMIT:,} bytes even with pictures {WIDTHS[-1]} px wide. Split it into pages.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ref"); parser.add_argument("page", type=pathlib.Path)
    parser.add_argument("--name", required=True); parser.add_argument("--public", action="store_true")
    args = parser.parse_args()
    ref = re.fullmatch(r"([\w.-]+/[\w.-]+)#(\d+)", args.ref)
    if not ref:
        sys.exit("write the target as owner/repo#number")
    if not re.fullmatch(r"\w(?:[\w .-]*\w)?", args.name) or args.name.isdigit():
        sys.exit("the name starts and ends with a letter or number, holds only letters, numbers, spaces, . - _, and is not only digits")
    repo, number = ref.groups()
    kind = "embedded_html" if args.page.suffix in (".html", ".htm") else "generic"
    text = args.page.read_text()
    if kind == "generic" and re.search(r"!\[[^\]]*\]\((?!https?:)", text):
        sys.exit("nothing published: Markdown cannot hold local pictures here. Write the page as HTML.")
    if not gh(f"repos/{repo}")["private"] and not args.public:
        sys.exit(f"nothing published: {repo} is public, so anyone could read this. Check it holds nothing of the owner's, then add --public.")
    page, width = with_pictures(text, args.page.parent) if kind == "embedded_html" else (text, 0)
    if "pull_request" in gh(f"repos/{repo}/issues/{number}"):
        head = gh(f"repos/{repo}/pulls/{number}")["head"]["sha"]
        saved = gh(f"repos/{repo}/pulls/{number}/artifacts/{urllib.parse.quote(args.name)}", "PUT", type=kind, body=page, commit_oid=head)
        url = f"https://github.com/{repo}/pull/{number}/artifacts/{saved['number']}"
    else:
        base, me = f"repos/{repo}/issues/{number}/artifacts", gh("user")["login"]
        same = [a for a in gh(f"{base}?per_page=100") if a["name"] == args.name and a["creator"]["login"] == me]
        if same and same[0]["type"] != kind:
            sys.exit(f"nothing published: \"{args.name}\" is already there as {same[0]['type']}, and GitHub cannot change that. Use another name.")
        saved = gh(f"{base}/{same[0]['number']}", "PATCH", body=page) if same else gh(base, "POST", type=kind, name=args.name, body=page)
        url = saved["html_url"]
    print(url + (f"  (pictures up to {width} px wide)" if width else ""))


if __name__ == "__main__":
    main()
