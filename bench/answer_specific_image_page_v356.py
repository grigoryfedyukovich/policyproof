"""Observe one server-HTML primary-gallery label tied to the exact API asset."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

from bench import answer_specific_aic_http as http
from bench import answer_specific_fact_completion as base
from bench import answer_specific_image_label_v356 as labels
from bench.answer_specific_review import Record

PROTOCOL = "answer-specific-exact-image-page-label-v3.5.6"
_VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
_INERT = {"script", "style", "template", "noscript"}


class PageSpecification(Record):
    source_url: base.Text
    snapshot_sha256: base.SHA


class _Gallery(HTMLParser):
    def __init__(self, text: str):
        super().__init__(convert_charrefs=True)
        self.text = text
        self.lines = [0]
        for m in re.finditer("\n", text):
            self.lines.append(m.end())
        self.stack: list[str] = []
        self.canonicals: list[dict[str, Any]] = []
        self.galleries: list[dict[str, Any]] = []
        self.active: dict[str, Any] | None = None
        self.hero_depth: int | None = None
        self.caption: dict[str, Any] | None = None
        self.invalid = False

    def _position(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def _quote(self, start: int, end: int) -> dict[str, Any]:
        return {"start": start, "end": end, "quote": self.text[start:end]}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        inert = bool(_INERT.intersection(self.stack))
        attr = dict(attrs)
        start = self._position()
        raw = self.get_starttag_text()
        if raw is None:
            self.invalid = True
            return
        gallery = tag == "header" and "headerGallery" in (attr.get("data-behavior") or "").split()
        relevant = (
            (tag == "link" and "canonical" in (attr.get("rel") or "").split())
            or gallery
            or self.active is not None
            and (
                "data-gallery-hero" in attr
                or "data-gallery-credit" in attr
                or tag == "img"
                and self.hero_depth is not None
            )
        )
        if not inert and relevant and len(attrs) != len(attr):
            self.invalid = True
        if not inert and tag == "link" and "canonical" in (attr.get("rel") or "").split():
            self.canonicals.append(
                {"url": attr.get("href"), "citation": self._quote(start, start + len(raw))}
            )
        if not inert and gallery:
            if self.active is not None:
                self.invalid = True
            else:
                self.active = {"depth": len(self.stack) + 1, "images": [], "captions": []}
                self.galleries.append(self.active)
        if not inert and self.active is not None:
            if tag == "source" and self.hero_depth is not None:
                self.invalid = True
            if "data-gallery-hero" in attr:
                if self.hero_depth is not None:
                    self.invalid = True
                self.hero_depth = len(self.stack) + 1
            if tag == "img" and self.hero_depth is not None:
                self.active["images"].append(
                    {"attrs": attr, "citation": self._quote(start, start + len(raw))}
                )
            if "data-gallery-credit" in attr:
                if self.caption is not None or tag in _VOID:
                    self.invalid = True
                self.caption = {
                    "tag": tag,
                    "depth": len(self.stack) + 1,
                    "start": start,
                    "text": [],
                }
        if tag not in _VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            if self.active is not None and tag in {"header", "div", "span", "a", "picture"}:
                self.invalid = True
            self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if self.caption is not None and not _INERT.intersection(self.stack):
            self.caption["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        if self.active is not None and (not self.stack or self.stack[-1] != tag):
            self.invalid = True
        depth = len(self.stack)
        if (
            self.caption is not None
            and self.caption["depth"] == depth
            and self.caption["tag"] == tag
        ):
            end = self.text.find(">", self._position()) + 1
            if self.active is not None:
                self.active["captions"].append(
                    {
                        "label": " ".join("".join(self.caption["text"]).split()),
                        "citation": self._quote(self.caption["start"], end),
                    }
                )
            self.caption = None
        if self.hero_depth == depth:
            self.hero_depth = None
        if self.active is not None and self.active["depth"] == depth and tag == "header":
            self.active = None
        if tag in self.stack:
            while self.stack.pop() != tag:
                pass


def observe_page_label(
    observations: dict[str, Any], specification: dict[str, Any] | PageSpecification, raw: bytes
) -> dict[str, Any]:
    labels.verify_observations(observations)
    spec = PageSpecification.model_validate(specification)
    if type(raw) is not bytes or len(raw) > labels.MAX_DOCUMENT_BYTES:
        raise ValueError("bounded literal page bytes required")
    value: dict[str, Any] = {
        "format": PROTOCOL,
        "observations_sha256": observations["record_sha256"],
        "specification": spec.model_dump(mode="json"),
        "page_raw_hex": raw.hex(),
        "status": "unresolved",
        "observed_label": None,
        "citations": [],
        "source_authenticity_verified": False,
        "semantic_truth_verified": False,
        "publication_authority": "none",
        "observation_kind": "server_HTML_primary_gallery_caption",
    }
    try:
        pair = observations["specification"]
        http._validate_page_url(spec.source_url, pair["object_id"])
        if observations["identity_status"] != "matched" or base._sha(raw) != spec.snapshot_sha256:
            raise ValueError("API identity join or page hash is unresolved")
        parser = _Gallery(raw.decode("utf8"))
        parser.feed(parser.text)
        parser.close()
        if (
            parser.invalid
            or parser.active is not None
            or len(parser.galleries) != 1
            or len(parser.canonicals) != 1
        ):
            raise ValueError("one unambiguous closed primary gallery and canonical link required")
        gallery = parser.galleries[0]
        if (
            parser.canonicals[0]["url"] != spec.source_url
            or len(gallery["images"]) != 1
            or len(gallery["captions"]) != 1
        ):
            raise ValueError("canonical, primary image or gallery caption is ambiguous")
        image = gallery["images"][0]
        attr = image["attrs"]
        prefix = "https://www.artic.edu/iiif/2/" + pair["asset_id"]
        srcset = (attr.get("data-srcset") or "").strip()
        sources = re.findall(r"https://[^\s]+", srcset)

        def same_asset(url: str) -> bool:
            parsed = urlsplit(url)
            return (
                url.startswith(prefix + "/")
                and not parsed.query
                and not parsed.fragment
                and "%" not in parsed.path
                and all(x not in {".", ".."} for x in parsed.path.split("/"))
            )

        if (
            attr.get("data-iiifid") != prefix
            or re.fullmatch(r"(?:https://[^\s]+\s+[1-9][0-9]*w(?:,\s*|$))+", srcset) is None
            or any(not same_asset(x) for x in sources)
            or attr.get("data-src") is not None
            and not same_asset(attr["data-src"])
            or attr.get("src") is not None
            and not attr["src"].startswith("data:image/")
            and not same_asset(attr["src"])
        ):
            raise ValueError("primary gallery image differs from the exact API asset")
        caption = gallery["captions"][0]
        value.update(
            status="observed",
            observed_label=caption["label"],
            citations=[parser.canonicals[0]["citation"], image["citation"], caption["citation"]],
            reason="Exact canonical artwork and primary gallery UUID/srcset bind the literal server caption.",
        )
    except (KeyError, IndexError, ValueError, UnicodeError) as error:
        value["reason"] = str(error)
    return {**value, "record_sha256": base._sha(base._bytes(value))}


def verify_page_label(value: dict[str, Any], observations: dict[str, Any]) -> None:
    labels._same(
        value,
        observe_page_label(
            observations, value["specification"], bytes.fromhex(value["page_raw_hex"])
        ),
    )
