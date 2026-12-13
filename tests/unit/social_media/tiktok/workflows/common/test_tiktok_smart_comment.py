"""Commenter une vidéo TikTok — et surtout, ne pas commenter.

Deux trous refermés le 2026-08-30.

Le premier : la branche commentaire du workflow était `# TODO: Implement commenting` suivi d'un
`pass`. La probabilité et le plafond par session étaient tous deux lus et honorés — un run réglé
pour commenter 30 % du temps tirait le dé, décidait oui, ne faisait rien, et rapportait zéro
commentaire comme si le dé avait dit non. La config du bridge ne transmettait ni la probabilité
ni les textes, donc même une fois la branche écrite elle n'aurait rien eu à poster.

Le second : le smart comment n'existait pas côté TikTok, faute des actions d'écriture — livrées
depuis. Les trois décisions AUTOUR de la génération (quelle langue, est-ce un refus, qu'a dit ce
compte récemment) sont les décisions **partagées**, extraites du hook Instagram sans les modifier,
pour que les deux plateformes posent les mêmes questions.

Ce que ces tests gardent surtout, c'est le **silence** : `None` est une décision de ne rien dire,
jamais une raison de retomber sur un texte générique. Une ligne passe-partout sous la vidéo d'un
inconnu est la signature de bot la plus reconnaissable qui soit.
"""

import pytest

from taktik.core.social_media.tiktok.workflows.common.ai_hooks import generate_tiktok_comment


@pytest.fixture(autouse=True)
def _no_production_database(monkeypatch):
    """Aucun test de ce fichier ne touche la base de production. Les DEUX sens comptent.

    La lecture d'abord : le garde anti-tic lit `posted_comments` en best-effort, donc sans ceci
    chaque test ouvre la vraie base pour y lire douze lignes.

    L'écriture ensuite : `_try_comment_video` enregistre ce qu'il publie. Un test qui écrit dans
    la base de production salit les données et nourrit le garde anti-tic avec des phrases que
    personne n'a publiées.
    """
    monkeypatch.setattr(
        "taktik.core.database.instagram_posted_comments.InstagramPostedComments.recent_texts",
        staticmethod(lambda account_id=None, limit=12, platform="instagram": []),
    )
    monkeypatch.setattr(
        "taktik.core.database.instagram_posted_comments.InstagramPostedComments.record",
        staticmethod(lambda **kwargs: None),
    )


class _FakeImage:
    def save(self, path, format=None):  # noqa: A002 - PIL's own keyword
        return None

    def crop(self, box):
        return self


class _Screen:
    """Un device brut, avec une légende qu'on choisit."""

    def __init__(self, caption=None, capture=True):
        self.caption = caption
        self.capture = capture

    def screenshot(self, *args, **kwargs):
        if args or kwargs:
            raise TypeError("unsupported")
        return _FakeImage() if self.capture else None

    def xpath(self, selector):
        caption = self.caption
        found = [_Node(caption)] if (caption and "desc" in selector) else []

        class _Query:
            @staticmethod
            def all():
                return found

        return _Query()


class _Node:
    def __init__(self, text):
        self.text = text


PERSONA = {"niche": "Business en ligne pour créateurs", "language": "fr"}
CAPTION_FR = "Le secret de ma réussite en bio"
CAPTION_EN = "This is the secret of my success, the full video is on my profile"
COMMENT_FR = "Ce secret de réussite donne envie d'en savoir plus"


def _models(writer_answer=None, **kwargs):
    """The two comment models of a real AI service, answered by a script (`unit/ai_comment_models.py`)."""
    from unit.ai_comment_models import two_locks

    return two_locks(writer_answer, **kwargs)


def _written(**fields):
    from unit.ai_comment_models import written

    return written(**fields)


# --- ce qui se publie ---------------------------------------------------------------------------


def test_a_comment_is_generated_from_the_caption_and_the_capture_on_screen():
    from taktik.core.ai.openrouter_policy import MODEL_COMMENT_DECISION, MODEL_COMMENT_WRITING

    ai, models = _models(_written(anchor="secret de ma réussite", comment=COMMENT_FR))
    comment = generate_tiktok_comment(ai, _Screen(CAPTION_FR), "demo_creator", account_persona=PERSONA)

    assert comment["comment"] == COMMENT_FR
    assert comment["language"] == "fr", "l'enregistrement doit porter la langue du COMMENTAIRE"
    assert comment["post_caption"] == CAPTION_FR
    assert models.models() == [MODEL_COMMENT_DECISION, MODEL_COMMENT_WRITING], "les deux verrous voient la video"
    assert all(call["image"] for call in models.calls)
    assert CAPTION_FR in models.writer_call()["user"]
    assert "TikTok" in models.writer_system()


def test_the_anti_tic_guard_reads_tiktok_history_not_instagram():
    """Le garde anti-tic montre au modèle ce que CE compte vient de publier. Lire l'historique
    Instagram lui montrerait la voix d'une autre plateforme."""
    import taktik.core.database.instagram_posted_comments as module

    seen = {}
    original = module.InstagramPostedComments.recent_texts
    module.InstagramPostedComments.recent_texts = staticmethod(
        lambda account_id=None, limit=12, platform="instagram": seen.setdefault("platform", platform) or []
    )
    try:
        ai, _ = _models()
        generate_tiktok_comment(ai, _Screen("une légende"), "demo_creator", account_persona=PERSONA)
    finally:
        module.InstagramPostedComments.recent_texts = original

    assert seen["platform"] == "tiktok"


# --- ce qui ne se publie PAS --------------------------------------------------------------------


def test_nothing_to_react_to_means_no_comment():
    """Ni légende ni capture : il n'y a rien à commenter, et l'appel IA n'est pas payé."""
    ai, models = _models()

    assert generate_tiktok_comment(ai, _Screen(None, capture=False), "demo_creator") is None
    assert models.calls == []


def test_a_caption_without_a_capture_is_not_commented():
    """Les deux verrous voient la video : sans capture, la legende seule ne suffit plus."""
    ai, models = _models()

    assert generate_tiktok_comment(ai, _Screen(CAPTION_FR, capture=False), "demo_creator",
                                   account_persona=PERSONA) is None
    assert models.calls == []


def test_an_english_caption_is_answered_in_english():
    """La regle partagee : {langue du compte, anglais}. L'anglais est toujours admis."""
    ai, _ = _models(_written(anchor="full video", comment="The full video is worth the wait"))

    comment = generate_tiktok_comment(ai, _Screen(CAPTION_EN), "someone", account_persona=PERSONA)

    assert comment["language"] == "en"


def test_a_spanish_caption_is_not_commented_by_a_french_account():
    """Une legende que le detecteur ne nomme pas prend la branche « non detectee » et recoit un
    commentaire dans la langue du compte, et TikTok n'a pas le garde par l'image d'Instagram.
    L'espagnol nomme, la regle partagee se tait, et l'appel IA n'est pas paye."""
    ai, models = _models()
    caption = "Este es el secreto de mi exito, mira el video completo en mi perfil ahora mismo"

    assert generate_tiktok_comment(ai, _Screen(caption), "alguien", account_persona=PERSONA) is None
    assert models.calls == []


def test_an_undetected_caption_falls_back_to_the_account_language():
    """Une legende qui ne dit rien de sa langue (trop courte, emoji, hashtags) garde la branche
    « non detectee » : le commentaire suit la langue du compte, comme avant."""
    ai, _ = _models(_written(anchor="la lumière du soir", anchor_source="image",
                             comment="Cette lumière du soir rend la scène superbe"))

    comment = generate_tiktok_comment(ai, _Screen("🔥🔥 #fyp #viral"), "alguien", account_persona=PERSONA)

    assert comment["language"] == "fr"


def test_an_account_without_a_known_language_writes_only_french_or_english():
    """Sans persona, la langue du compte est inconnue. Il suit une legende francaise ou anglaise,
    jamais une autre : un compte qui commente en espagnol sous une video espagnole parait
    etrange quand il ne parle que francais."""
    ai, models = _models(_written(anchor="secret de ma réussite", comment=COMMENT_FR))
    spanish = "Este es el secreto de mi exito, mira el video completo en mi perfil ahora mismo"

    assert generate_tiktok_comment(ai, _Screen(spanish), "alguien", account_persona=None) is None
    assert models.calls == []

    assert generate_tiktok_comment(ai, _Screen(CAPTION_FR), "demo_creator")["language"] == "fr"


def test_an_apology_is_not_a_comment():
    """Un modele de vision qui n'a pas vu la video repond par une excuse. La publier annonce a
    voix haute qu'une machine ecrit."""
    apology = "I can't see the image, but here is what I would say"
    ai, _ = _models(_written(anchor="full video", comment=apology, safe_comment=apology))

    assert generate_tiktok_comment(ai, _Screen(CAPTION_EN), "demo_creator", account_persona=PERSONA) is None


def test_a_paragraph_is_not_a_comment_either():
    """L'autre moitie du meme garde : le modele poli qui ne dit pas qu'il n'a pas vu, et ecrit
    un paragraphe sur ce qu'il dirait."""
    paragraph = "Voici " + "un commentaire tres long " * 12
    ai, _ = _models(_written(anchor="la vidéo", anchor_source="image", comment=paragraph, safe_comment=paragraph))

    assert generate_tiktok_comment(ai, _Screen("une légende"), "demo_creator", account_persona=PERSONA) is None


def test_the_first_lock_can_decline_a_video_and_nothing_is_written():
    from unit.ai_comment_models import DECISION_OTHER
    from taktik.core.ai.openrouter_policy import MODEL_COMMENT_DECISION

    ai, models = _models(decision_answer=DECISION_OTHER)

    assert generate_tiktok_comment(ai, _Screen("une légende"), "demo_creator", account_persona=PERSONA) is None
    assert models.models() == [MODEL_COMMENT_DECISION]


def test_a_video_of_sexual_content_is_left_without_comment():
    """Sur TikTok, le fil de videos ne quitte pas encore la video : elle reste seulement sans commentaire."""
    from unit.ai_comment_models import DECISION_ADULT

    ai, models = _models(decision_answer=DECISION_ADULT)

    assert generate_tiktok_comment(ai, _Screen("une légende"), "demo_creator", account_persona=PERSONA) is None
    assert len(models.calls) == 1


def test_the_writer_may_still_refuse():
    ai, models = _models(_written(should_comment=False, decision_reason="Rien a dire de naturel."))

    assert generate_tiktok_comment(ai, _Screen("une légende"), "demo_creator", account_persona=PERSONA) is None
    assert len(models.calls) == 2


def test_a_provider_error_stays_silent_instead_of_raising_into_the_run():
    class _BoomAI:
        def generate_smart_comment(self, *args, **kwargs):
            raise RuntimeError("provider 502")

    assert generate_tiktok_comment(_BoomAI(), _Screen("une légende"), "demo_creator") is None


# --- la couture du workflow ----------------------------------------------------------------------


class _Workflow:
    """Le minimum du mixin d'interaction pour interroger la couture."""

    def __init__(self, texts=(), sheet_opens=True, posts=True):
        from taktik.core.social_media.tiktok.workflows.automation.followers.interaction import (
            VideoInteractionMixin,
        )

        self.__class__ = type("_W", (VideoInteractionMixin,), {})
        self.config = type("C", (), {"comment_texts": list(texts)})()
        self.device = object()
        self._current_profile_username = "demo_creator"
        self.posted = []
        self.logger = type("L", (), {"info": lambda *a: None, "debug": lambda *a: None,
                                     "warning": lambda *a: None})()
        self._comment_actions_instance = _Sheet(self, sheet_opens, posts)


class _Sheet:
    def __init__(self, workflow, opens, posts):
        self.workflow, self.opens, self.posts = workflow, opens, posts
        self.closed = False

    def open_comments(self):
        return self.opens

    def post_comment(self, text):
        self.workflow.posted.append(text)
        return self.posts

    def close_comments(self):
        self.closed = True
        return True


def test_a_run_with_no_comment_texts_posts_nothing():
    """Pas de liste par defaut : un run qui n'a rien configure ne doit pas inventer un « Nice! »."""
    workflow = _Workflow(texts=())

    assert workflow._try_comment_video() is False
    assert workflow.posted == []


def test_a_configured_text_is_published_and_the_sheet_is_closed():
    workflow = _Workflow(texts=["Excellent !"])

    assert workflow._try_comment_video() is True
    assert workflow.posted == ["Excellent !"]
    assert workflow._comment_actions_instance.closed, (
        "une feuille laissee ouverte cache la video suivante, et le swipe ferait defiler les "
        "commentaires a la place"
    )


def test_a_sheet_that_never_opens_is_not_a_posted_comment():
    workflow = _Workflow(texts=["Excellent !"], sheet_opens=False)

    assert workflow._try_comment_video() is False
    assert workflow.posted == []


def test_the_sheet_is_closed_even_when_posting_fails():
    workflow = _Workflow(texts=["Excellent !"], posts=False)

    assert workflow._try_comment_video() is False
    assert workflow._comment_actions_instance.closed


@pytest.mark.parametrize("given", ["Le texte de l'opérateur"])
def test_an_explicit_text_is_published_verbatim(given):
    workflow = _Workflow(texts=["autre chose"])

    assert workflow._try_comment_video(given) is True
    assert workflow.posted == [given]


def test_a_comment_written_in_another_language_than_asked_is_not_published():
    """Audit d'octobre 2026 : sous une legende anglaise, l'anglais demande, le modele ecrit en
    francais. Le generateur refuse ce commentaire (`ai/written_language.py`) ; TikTok ne publie
    rien et le dit dans le journal du run, avec la langue trouvee."""
    from unit.ai_written_texts import FRENCH_WHERE_ENGLISH_WAS_ASKED

    french = FRENCH_WHERE_ENGLISH_WAS_ASKED[3]
    ai, _ = _models(_written(anchor="full video", comment=french, safe_comment=french))
    logs = []

    comment = generate_tiktok_comment(
        ai, _Screen(CAPTION_EN), "someone", account_persona=PERSONA,
        log=lambda level, message: logs.append((level, message)),
    )

    assert comment is None
    assert any(level == "warning" and "fr" in message and "en" in message for level, message in logs), logs
