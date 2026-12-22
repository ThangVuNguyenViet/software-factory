#!/usr/bin/env python3
"""Put a page on a GitHub issue or pull request, in its Artifacts tab.

  github_page.py owner/repo#12 --name "Proof" page.html        pictures beside the page are put inside it
  github_page.py owner/repo#12 --name "Proof" page.md          text only
  ... --commit <full sha>        needed on a pull request: the commit the page describes
  ... --public        needed for a public repository, where anyone can read the page

Running it again with the same name saves a new version. GitHub lists a PR's pages for its newest commit first, so publish again after a push.
It uses GitHub's REST API through `gh`. A cloud thread may send only JSON, at most about 1 MB: pictures go inside the HTML,
shrunk until they fit, and a video goes as a link. GitHub's own `gh pr-artifact --attach` uploads files, so it is refused there.
"""
import argparse, base64, html, io, json, pathlib, re, subprocess, sys, urllib.parse
from html.parser import HTMLParser

LIMIT = 1_000_000
TALLEST = 16_000  # WebP stops at 16383
WIDTHS = (1600, 1200, 900, 700, 500)


def gh(path, method="GET", **fields):
    cmd = ["gh", "api", "-X", method, path] + (["--input", "-"] if fields else [])
    done = subprocess.run(cmd, input=json.dumps(fields) if fields else None, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"{method} {path} failed, nothing more was written: {done.stderr.strip() or done.stdout.strip()}")
    return json.loads(done.stdout)


def data_uri(path, width):
    if path.suffix.lower() == ".svg":
        return "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode()
    from PIL import Image, ImageOps
    try:
        with Image.open(path) as image:
            if getattr(image, "is_animated", False):
                sys.exit(f"nothing published: {path.name} moves, and only its first frame would show. Link to it instead.")
            image = ImageOps.exif_transpose(image).convert("RGBA")
    except OSError as error:
        sys.exit(f"nothing published: {path.name} cannot be read as a picture: {error}")
    scale = min(1, width / image.width, TALLEST / image.height)
    if scale < 1:
        image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
    out = io.BytesIO()
    image.save(out, "WEBP", quality=80)
    return "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode()


class Pictures(HTMLParser):
    """Finds each local <img src>, and every other local file the page names, which would be missing once published."""

    def __init__(self, text):
        super().__init__()
        self.found, self.refused = [], [m for m in re.findall(r"url\(\s*[\"']?([^\"')]+)", text) if is_local(m)]
        self.starts = [0]
        for line in text.split("\n"):
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        line, column = self.getpos()
        start = self.starts[line - 1] + column
        for name, value in attrs:
            if name in ("src", "srcset", "poster", "href", "data") and value and is_local(value):
                if (tag, name) == ("img", "src"):
                    others = "".join(f' {k}="{html.escape(v or "")}"' for k, v in attrs if k != "src")
                    self.found.append((start, start + len(self.get_starttag_text()), value, others))
                else:
                    self.refused.append(value)

    handle_startendtag = handle_starttag


def is_local(address):
    return not re.match(r"\s*(https?:|data:|mailto:|#|//)", address, re.I)


def with_pictures(text, folder):
    """The page with every local picture inside it, at the largest width that fits, and that width."""
    page = Pictures(text)
    if page.refused:
        sys.exit("nothing published, these would be missing from the page: " + ", ".join(sorted(set(page.refused))) + ". Use <img src> for pictures and full https links for the rest.")
    files = {src: folder / urllib.parse.unquote(src) for _, _, src, _ in page.found}
    missing = [src for src, file in files.items() if not file.is_file()]
    if missing:
        sys.exit("nothing published, pictures not found: " + ", ".join(sorted(missing)))
    for width in WIDTHS if files else (0,):
        inside = {src: data_uri(file, width) for src, file in files.items()}
        out, last = [], 0
        for start, end, src, others in page.found:
            out += [text[last:start], f'<img src="{inside[src]}"{others}>']
            last = end
        whole = "".join(out) + text[last:]
        if len(json.dumps(whole)) < LIMIT:
            return whole, width
    sys.exit(f"nothing published: the page is over {LIMIT:,} bytes" + (f" even with pictures {WIDTHS[-1]} px wide" if files else "") + ". Split it into pages.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ref"); parser.add_argument("page", type=pathlib.Path)
    parser.add_argument("--name", required=True); parser.add_argument("--commit"); parser.add_argument("--public", action="store_true")
    args = parser.parse_args()
    ref = re.fullmatch(r"([\w.-]+/[\w.-]+)#(\d+)", args.ref)
    if not ref:
        sys.exit("write the target as owner/repo#number")
    if not re.fullmatch(r"\w(?:[\w .-]*\w)?", args.name) or args.name.isdigit():
        sys.exit("the name starts and ends with a letter or number, holds only letters, numbers, spaces, . - _, and is not only digits")
    repo, number = ref.groups()
    kind = "embedded_html" if args.page.suffix.lower() in (".html", ".htm") else "generic"
    text = args.page.read_text()
    if kind == "generic" and re.search(r"!\[[^\]]*\]\((?!https?:)|<img\b|!\[[^\]]*\]\[", text, re.I):
        sys.exit("nothing published: a Markdown page holds only ![pictures](https://…) here. Write the page as HTML.")
    if not gh(f"repos/{repo}")["private"] and not args.public:
        sys.exit(f"nothing published: {repo} is public, so anyone could read this. Check it holds nothing of the owner's, then add --public.")
    page, width = with_pictures(text, args.page.parent) if kind == "embedded_html" else (text, 0)
    if "pull_request" in gh(f"repos/{repo}/issues/{number}"):
        if not re.fullmatch(r"[0-9a-f]{40}", args.commit or ""):
            sys.exit("nothing published: name the commit this page describes, --commit <full 40-letter sha>")
        head = gh(f"repos/{repo}/pulls/{number}")["head"]["sha"]
        saved = gh(f"repos/{repo}/pulls/{number}/artifacts/{urllib.parse.quote(args.name)}", "PUT", type=kind, body=page, commit_oid=args.commit)
        url = f"https://github.com/{repo}/pull/{number}/artifacts/{saved['number']}"
        if args.commit != head:
            print(f"note: the PR has moved on to {head[:7]}, so GitHub does not list this page by default", file=sys.stderr)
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
