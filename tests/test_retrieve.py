import itertools

import pytest

from dome_copilot.core import retrieve
from dome_copilot.core.retrieve import PASSAGE, PIECE, Index, Passage, fuse, merge, passages, pieces


def filler(seed: int, count: int) -> list[str]:
    return [
        f"Sentence {seed}-{i} tells of glass marbles and their colours in plain words."
        for i in range(count)
    ]


def test_pieces_start_at_headings_and_paragraphs_and_keep_their_page():
    page_one = "\n".join(["1 Introduction", *filler(1, 3), "", "A new paragraph starts here."])
    page_two = "\n".join(["2.1 Data sets", *filler(2, 2)])
    found = pieces([page_one, page_two], numbered=True)
    assert [(p.page, p.text.split("\n")[0], p.heading) for p in found] == [
        (1, "1 Introduction", True),
        (1, "A new paragraph starts here.", False),
        (2, "2.1 Data sets", True),
    ]
    assert pieces([page_one], numbered=False)[0].page is None


def test_long_text_is_cut_into_short_pieces_at_sentences():
    found = pieces([" ".join(filler(3, 200))], numbered=True)
    assert len(found) > 10
    assert all(len(p.text) <= PIECE for p in found)
    assert all(p.text.endswith(".") for p in found[:-1])
    assert "".join(p.text for p in found).replace(" ", "") == " ".join(filler(3, 200)).replace(
        " ", ""
    )


def test_passages_overlap_and_cover_every_piece():
    found = pieces(["\n\n".join(filler(4, 300))], numbered=True)
    made = passages(found, 0)
    assert made[0].start == 0
    assert made[-1].end == len(found)
    for before, after in itertools.pairwise(made):
        assert after.start < before.end  # some text in common, as no heading is in the way
        assert after.start > before.start
        shared = sum(len(p.text) + 1 for p in found[after.start : before.end])
        assert 0 < shared <= retrieve.OVERLAP
    for passage in made:
        assert sum(len(p.text) + 1 for p in found[passage.start : passage.end]) <= PASSAGE


def test_a_heading_starts_a_passage_once_it_is_half_full():
    page = "\n\n".join([*filler(5, 40), "3 Results", *filler(6, 40)])
    found = pieces([page], numbered=True)
    starts = [found[p.start].text.split("\n")[0] for p in passages(found, 0)]
    assert "3 Results" in starts


def test_fusion_order():
    assert fuse([[0, 1, 2], [2, 1, 0]]) == [0, 2, 1]
    assert fuse([[5, 3], [3]]) == [3, 5]
    assert fuse([]) == []


def test_merging_joins_overlapping_and_touching_passages_in_paper_order():
    found = [
        Passage(0, 8, 12),
        Passage(1, 0, 3),
        Passage(0, 0, 4),
        Passage(0, 3, 6),
        Passage(0, 6, 8),
    ]
    assert merge(found) == [Passage(0, 0, 12), Passage(1, 0, 3)]
    assert merge([Passage(0, 5, 6), Passage(0, 5, 6)]) == [Passage(0, 5, 6)]


def paper(pages: int = 30) -> list[str]:
    out = []
    for n in range(pages):
        lines = filler(n, 40)
        if n == 17:
            lines[5] = "The zircon benchmark scored 0.93 on held out marbles."
        out.append("\n".join(lines))
    return out


def test_exact_words_find_their_passage_and_no_more_than_five_come_back():
    index = Index([paper()], numbered=True)
    assert len(index.passages) > 20
    found = index.search("zircon benchmark")
    assert 1 <= len(found) <= retrieve.TOP
    assert "zircon" in index.text(found[0]) or any("zircon" in index.text(p) for p in found)
    assert merge(found) == found
    many = index.search("marbles colours plain words sentence")
    assert len(many) <= retrieve.TOP


def test_vectors_and_words_are_fused():
    index = Index([paper()], numbered=True)
    target = 7
    vectors = [
        [1.0 if i == j else 0.0 for j in range(len(index.passages))]
        for i in range(len(index.passages))
    ]
    index.add_vectors(vectors)
    found = index.search("zircon benchmark", vectors[target], top=3)
    texts = [index.text(p) for p in found]
    assert any("zircon" in t for t in texts)
    assert any(index.text(index.passages[target]) in t for t in texts)
    with pytest.raises(ValueError, match="one vector"):
        index.add_vectors(vectors[:-1])


def test_passages_are_shown_with_their_document_and_pages():
    index = Index([paper(3), ["Supplementary table of marble sizes."]], numbered=True)
    shown = index.render(merge(index.passages))
    assert shown.startswith("[Passage 1]\n[Document 0: the paper]\n[Page 1]")
    assert "[Page 2]" in shown
    assert "[Document 1: supplementary material]\n[Page 1]" in shown
    short = index.render(index.passages, most=5000)
    assert len(short) <= 5000 + PASSAGE


def test_open_full_text_has_no_pages():
    index = Index([["\n".join(filler(9, 10))]], numbered=False)
    assert "[Page" not in index.render(index.passages)
