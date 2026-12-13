"""Which of the two comments gets published is decided HERE, in code — never by the model.

Measured on 2026-09-09: offering the generic register to the model as an equal option makes it
take that option by default (bland answers 5 -> 10 of 18, average length 97 -> 63 characters).
So the model writes both and states its anchor, and where it took it (`anchor_source`); this module
verifies an anchor taken from words against the author's words, and picks. An anchor named in the
image passes as it is: the writer sees the image, and no text can prove it wrong.
"""

from unit.ai_comment_models import two_locks, written

CAPTION = "Sous la chaleur de la pluie, reflets sur les paves"


def generate(payload, **kwargs):
    service, _models = two_locks(payload)
    return service.generate_smart_comment("x", post_screenshot_path="post.png", post_caption=CAPTION,
                                          language="fr", **kwargs)


def test_a_verified_anchor_publishes_the_specific_comment():
    result = generate(written(anchor="les reflets sur les paves", anchor_source="caption",
                              comment="Ces reflets sur les paves sont dingues"))

    assert result["anchor_ok"] is True
    assert result["used_safe_comment"] is False
    assert result["comment"] == "Ces reflets sur les paves sont dingues"


def test_an_unverifiable_anchor_publishes_the_safe_comment():
    """The invention never reaches the thread, and nothing is dropped: a comment is still posted."""
    result = generate(written(anchor="des cakes", anchor_source="caption",
                              comment="J adore l idee de l integrer dans des cakes",
                              safe_comment="Cette lumiere est superbe"))

    assert result["anchor_ok"] is False
    assert result["used_safe_comment"] is True
    assert result["comment"] == "Cette lumiere est superbe"


def test_an_anchor_with_no_source_said_is_checked_as_words():
    result = generate(written(anchor="des cakes", anchor_source="", comment="Ces cakes ont l air bons",
                              safe_comment="Cette lumiere est superbe"))

    assert result["used_safe_comment"] is True


def test_an_anchor_named_in_the_image_is_not_checked_against_the_caption():
    result = generate(written(anchor="un parapluie orange", anchor_source="image",
                              comment="Ce parapluie orange sous la pluie, quelle idee"))

    assert result["anchor_ok"] is True and result["used_safe_comment"] is False
    assert result["comment"] == "Ce parapluie orange sous la pluie, quelle idee"


def test_without_a_fallback_the_comment_stands_rather_than_the_run_breaking():
    """A half-formed answer is the provider's known failure, not a reason to post nothing — the
    anchor verdict is still reported so the case stays countable."""
    result = generate(written(anchor="des cakes", anchor_source="caption", comment="Un commentaire",
                              safe_comment=""))

    assert result["anchor_ok"] is False and result["used_safe_comment"] is False
    assert result["comment"] == "Un commentaire"


def test_a_declined_post_is_not_rescued_by_the_fallback():
    """`should_comment: false` means DO NOT COMMENT. Publishing the safe comment there would
    turn a deliberate refusal into a post, which is worse than the invention it guards against.
    """
    result = generate(written(anchor="des cakes", comment="", safe_comment="Joli", should_comment=False))

    assert result["should_comment"] is False
    assert result["comment"] == ""
