from pdfbench.align import align_documents, iou, kendall_tau_distance, text_loss_ratio
from pdfbench.schema import Block, BlockType, Document


def _blk(i: int, page: int, text: str, btype: BlockType = BlockType.paragraph, bbox=None) -> Block:
    return Block(
        id=f"p{page}_b{i}",
        page=page,
        type=btype,
        text=text,
        bbox=bbox,
        reading_order=i,
        engine_raw_type="t",
    )


def test_iou() -> None:
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0


def test_align_by_bbox_and_text() -> None:
    a = Document(
        source_pdf="x.pdf",
        engine="a",
        blocks=[
            _blk(1, 1, "Hello world", bbox=[0, 0, 100, 20]),
            _blk(2, 1, "Only in A", bbox=[0, 40, 100, 60]),
        ],
    )
    b = Document(
        source_pdf="x.pdf",
        engine="b",
        blocks=[
            _blk(1, 1, "Hello world", btype=BlockType.heading, bbox=[1, 1, 99, 19]),
            _blk(2, 1, "Only in B", bbox=[0, 80, 100, 100]),
        ],
    )
    rep = align_documents(a, b, iou_threshold=0.3, text_threshold=0.9)
    assert rep.matched == 1
    assert rep.only_a == 1
    assert rep.only_b == 1
    assert rep.type_agreement == 0.0
    assert rep.text_sim_mean is not None and rep.text_sim_mean > 0.9


def test_kendall_and_text_loss() -> None:
    assert kendall_tau_distance([1, 2, 3], [1, 2, 3]) == 0.0
    assert kendall_tau_distance([1, 2, 3], [3, 2, 1]) == 1.0
    loss = text_loss_ratio("one two three", [_blk(1, 1, "one two")])
    assert 0.3 < loss < 0.4
