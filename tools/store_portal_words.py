"""Words of controls and paths that send, publish, price, agree to or delete something.

Usage: from store_portal_words import letters, refused_word

The list is a safety net under the allowlist, not a translation: a project may add words with
[store.portal] refuse_words and cannot remove any.
"""

import re
import unicodedata

# Stems, matched inside the letters of a text. Short ones that hide in ordinary words
# ("cena", "preco", "borrar") are left out or spelled longer.
STEMS = (
    # English
    *("submit", "submis", "publish", "publication", "price", "pricing", "accept", "agree"),
    *("delet", "remov", "purchase", "checkout", "golive"),
    *("sendforreview", "sendtoreview", "sendforapproval", "sendchanges", "rollout"),
    # Sending for review and rolling out, in the languages below
    *("prüfungsenden", "pruefungsenden", "prüfungeinsenden", "prüfungübermitteln"),
    *("änderungensenden", "aenderungensenden", "änderungenübermitteln", "ausrollen"),
    *("déployer", "déploiement", "lanzar", "desplegar", "mandararevisión", "mandarcambios"),
    *("lançar", "implantar", "rilascia", "distribuisci", "versturen", "uitrollen"),
    *("wdroż", "wdróż", "wdraża", "выпустить", "раскатить"),
    *("審査に送", "審査へ送", "変更を送", "ロールアウト"),
    *("送审", "送審", "发送审", "發送審", "发送更改", "傳送變更", "發送變更", "推出"),
    *("검토요청", "변경사항전송", "변경사항보내", "출시"),
    # German
    *("veröffentlich", "veroeffentlich", "einreich", "absend", "preis", "akzeptier"),
    *("zustimm", "lösch", "loesch", "entfern", "freigeb"),
    # French, Spanish, Portuguese, Italian
    *("publier", "publiez", "soumettre", "soumett", "envoyer", "prix", "tarif", "supprim"),
    *("retirer", "publicar", "publique", "enviar", "precio", "aceptar", "acepte", "elimin"),
    *("borrar", "preço", "aceitar", "excluir", "apagar", "remover", "pubblic", "invia"),
    *("prezzo", "accett", "cancella", "rimuov"),
    # Dutch, Polish
    *("publiceer", "publiceren", "indienen", "verzend", "prijs", "accepteer", "accepteren"),
    *("verwijder", "akkoord", "publikuj", "wyślij", "akceptuj", "zatwierd", "usuń", "cennik"),
    # Russian
    *("опубликов", "публик", "отправ", "цена", "стоимост", "принять", "принима", "соглас"),
    "удал",
    # Japanese, Chinese, Korean
    *("公開", "提出", "申請", "送信", "価格", "料金", "同意", "承認", "削除"),
    *("发布", "發布", "提交", "送出", "价格", "價格", "定价", "接受", "删除", "刪除", "移除"),
    *("게시", "제출", "가격", "동의", "수락", "삭제"),
)
# "publisher" names an account, not an action.
NAMES = ("publisher", "publishers")


def letters(text: str) -> str:
    """The letters of a text in one lower-case form, whatever separates them."""
    parts = re.findall(r"[^\W\d_]+", unicodedata.normalize("NFKC", text))
    return "".join(parts).lower()


def refused_word(*texts: str, extra: tuple[str, ...] = ()) -> str | None:
    """The first refused word in any text, whatever its case or separators."""
    for text in texts:
        spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", unicodedata.normalize("NFKC", text))
        parts = re.findall(r"[^\W\d_]+", spaced)
        joined = "".join(part.lower() for part in parts if part.lower() not in NAMES)
        joined = joined.replace("scroll", "")  # "scroll out" is no roll-out
        for stem in (*STEMS, *extra):
            if stem in joined:
                return stem
    return None
