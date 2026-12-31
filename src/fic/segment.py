"""Deterministic, source-linked retrieval chunks, not generated summaries."""
import re
from .models import Page

_WORD = re.compile(r"[^\W\d_]{4,}", re.UNICODE)

def _words(text):
    return set(_WORD.findall(text.casefold()))

def _ranges(text, maximum):
    start = 0
    while start < len(text):
        end = min(start + maximum, len(text))
        if end < len(text):
            # Prefer a whitespace boundary, without losing the separator or any character.
            candidates = [m.end() for m in re.finditer(r"\s+", text[start:end])]
            if candidates and candidates[-1] >= maximum // 2:
                end = start + candidates[-1]
        yield start, end
        start = end

def chunks_for(pages: list[Page], max_chars: int = 1400) -> list[dict]:
    """Group consecutive source blocks with headings and lexical changes as boundaries.

    A chunk's text is an exact sequence of referenced block slices joined by two
    newlines. Heading/lexical boundaries are heuristics, not semantic judgments.
    """
    if max_chars < 32:
        raise ValueError("chunk limit must be at least 32 characters")
    output, parts, refs = [], [], []
    length = 0
    previous = None
    title = None
    def flush():
        nonlocal parts, refs, length
        if refs:
            output.append({"id":f"chunk:{len(output)+1}", "title":title,
                           "text":"\n\n".join(parts), "references":refs})
        parts, refs, length = [], [], 0
    for page in pages:
        for block in page.blocks:
            if not block.text:
                continue
            if previous is not None:
                source_change = previous.source != block.source
                if source_change:
                    flush()
                    title = None
                if block.kind == "heading":
                    flush()
                    title = block.text
                elif not source_change and previous.kind in ("paragraph","ocr_line") and block.kind in ("paragraph","ocr_line"):
                    a,b=_words(previous.text),_words(block.text)
                    if len(a)>=6 and len(b)>=6 and len(a & b)/len(a | b)<0.08:
                        flush()
            elif block.kind == "heading":
                title = block.text
            for start,end in _ranges(block.text,max_chars):
                size=end-start
                if parts and length+2+size>max_chars:
                    flush()
                length += size + (2 if parts else 0)
                parts.append(block.text[start:end])
                refs.append({"block_id":block.id,"page":block.page,"source":block.source,"start":start,"end":end})
            previous=block
    flush()
    return output
