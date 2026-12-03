"""Language detection and the reply phrasebook for build 17.

detect_language() is plain code (script check + stopword scores). It is used twice: by the offline stand-in for the
triage step, and by the v2 language-match check, which runs on every drafted reply in both LIVE and OFFLINE mode.
The phrasebook is the offline stand-in's way to write in five languages; in LIVE mode Claude writes the reply.
"""
from __future__ import annotations

import re
from datetime import date

STOP = {
    "en": "the is a an to of and can could we our you your what time please my it for at in on there any with has been i "
          "this hi next door really not how much that do run where get two extra book us us",
    "es": "el la los las de del que es por favor para una un me pueden puedo cuál está estaba muy más hay en su se gracias "
          "hola con después sí habitación hemos ha le lo usted",
    "fr": "le la les de du des est à vous votre nous pour une un ce pas il elle bonjour merci avec quelle serait possible "
          "d'avoir c'est depuis chambre oui pourriez au sur ont été",
    "de": "der die das ist und wir sie ihr ihre ihnen bitte nicht ein eine einen im für mit zu uns es hallo sind schon "
          "wieder kaputt ja gibt um bis auf gerne vielleicht später mein hat habe kann unser unseren",
}
STOP = {k: set(v.split()) for k, v in STOP.items()}
ACCENTS = {"es": "ñ¿¡", "de": "ßäöü", "fr": "çèêàœùâîû"}
LANGS = ["en", "es", "fr", "de", "ja"]


def detect_language(text: str) -> tuple[str, float]:
    """(language, confidence). Japanese by script; others by stopword and accent scores. No signal -> English, low confidence."""
    if re.search(r"[぀-ヿ一-鿿]", text):
        return "ja", 0.99
    words = re.findall(r"[\w'’]+", text.lower())
    score = {l: sum(w in s for w in words) + 2 * sum(ch in text.lower() for ch in ACCENTS.get(l, "")) for l, s in STOP.items()}
    best = max(score, key=score.get)
    total = sum(score.values())
    if total == 0:
        return "en", 0.3
    return best, round(score[best] / total, 2)


# ---------- dates and money, localised ----------
_WD = {"en": "Mon Tue Wed Thu Fri Sat Sun", "es": "lunes martes miércoles jueves viernes sábado domingo",
       "fr": "lundi mardi mercredi jeudi vendredi samedi dimanche", "de": "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag",
       "ja": "月 火 水 木 金 土 日"}


def fmt_date(iso: str, lang: str) -> str:
    d = date.fromisoformat(iso)
    wd = _WD[lang].split()[d.weekday()]
    return {"en": f"{wd} {d.day} Dec", "es": f"{wd} {d.day} de diciembre", "fr": f"{wd} {d.day} décembre",
            "de": f"{wd}, {d.day}. Dezember", "ja": f"12月{d.day}日（{wd}）"}[lang]


def money(x: float, lang: str) -> str:
    x = int(round(abs(x)))
    return {"en": f"${x}", "ja": f"{x}ドル"}.get(lang, f"{x} $")


DEPT = {
    "housekeeping": {"en": "housekeeping", "es": "limpieza de habitaciones", "fr": "service d'étage", "de": "Housekeeping", "ja": "客室係"},
    "maintenance": {"en": "maintenance", "es": "mantenimiento", "fr": "maintenance", "de": "Haustechnik", "ja": "施設管理"},
    "front_office": {"en": "front desk", "es": "recepción", "fr": "réception", "de": "Rezeption", "ja": "フロント"},
    "concierge": {"en": "concierge", "es": "conserjería", "fr": "conciergerie", "de": "Concierge", "ja": "コンシェルジュ"},
    "f&b": {"en": "restaurant", "es": "restaurante", "fr": "restaurant", "de": "Restaurant", "ja": "レストラン"},
}
ITEM = {"late_checkout": {"en": "Late checkout", "es": "La salida tardía", "fr": "Le départ tardif", "de": "Der späte Check-out", "ja": "レイトチェックアウト"},
        "upgrade": {"en": "Your suite upgrade", "es": "La mejora a suite", "fr": "Le surclassement en suite", "de": "Das Suite-Upgrade", "ja": "スイートへのアップグレード"}}

T = {
    "greet": {"en": "Hello {name},", "es": "Hola, {name}:", "fr": "Bonjour {name},", "de": "Hallo {name},", "ja": "{name}様"},
    "service": {
        "en": "Thank you. I have sent your request to our {dept} team (ref {ref}); they will be with you shortly.",
        "es": "Gracias. He enviado su solicitud a nuestro equipo de {dept} (ref. {ref}); le atenderán en breve.",
        "fr": "Merci. J'ai transmis votre demande à notre équipe {dept} (réf. {ref}) ; elle arrive très vite.",
        "de": "Danke. Ich habe Ihre Anfrage an unser Team {dept} weitergeleitet (Ref. {ref}); es kümmert sich gleich darum.",
        "ja": "ありがとうございます。{dept}に依頼しました（番号 {ref}）。まもなく対応いたします。"},
    "offer_late_checkout": {
        "en": "Late checkout until 2 pm on {date} is available for {price}. Reply YES to confirm.",
        "es": "La salida tardía hasta las 14:00 del {date} está disponible por {price}. Responda SÍ para confirmar.",
        "fr": "Le départ tardif jusqu'à 14 h le {date} est disponible pour {price}. Répondez OUI pour confirmer.",
        "de": "Ein später Check-out bis 14 Uhr am {date} ist für {price} möglich. Antworten Sie mit JA, um zu bestätigen.",
        "ja": "{date}は14時までのレイトチェックアウトを{price}でご利用いただけます。ご希望の場合は「はい」とご返信ください。"},
    "offer_upgrade": {
        "en": "A suite is available for {nights} night(s) from {date} for {price} in total. Reply YES to confirm.",
        "es": "Hay una suite disponible {nights} noche(s) desde el {date} por {price} en total. Responda SÍ para confirmar.",
        "fr": "Une suite est disponible pour {nights} nuit(s) à partir du {date} pour {price} au total. Répondez OUI pour confirmer.",
        "de": "Eine Suite ist für {nights} Nacht/Nächte ab dem {date} für insgesamt {price} frei. Antworten Sie mit JA, um zu bestätigen.",
        "ja": "{date}から{nights}泊、スイートを合計{price}でご用意できます。ご希望の場合は「はい」とご返信ください。"},
    "decline_late_checkout": {
        "en": "I'm sorry, late checkout is not available on {date} because the hotel is full. We are happy to store your luggage for free.",
        "es": "Lo siento, la salida tardía no está disponible el {date} porque el hotel está completo. Le guardamos el equipaje gratis.",
        "fr": "Je suis désolé, le départ tardif n'est pas possible le {date} car l'hôtel est complet. Nous gardons vos bagages gratuitement.",
        "de": "Leider ist ein später Check-out am {date} nicht möglich, da das Hotel ausgebucht ist. Wir bewahren Ihr Gepäck gerne kostenlos auf.",
        "ja": "申し訳ございません。{date}は満室のため、レイトチェックアウトをお受けできません。お荷物は無料でお預かりします。"},
    "decline_upgrade": {
        "en": "I'm sorry, no suite is free for every night of your stay. We will let you know if one opens up.",
        "es": "Lo siento, no hay ninguna suite libre para todas las noches de su estancia. Le avisaremos si se libera una.",
        "fr": "Je suis désolé, aucune suite n'est libre pour toutes les nuits de votre séjour. Nous vous préviendrons si une suite se libère.",
        "de": "Leider ist für Ihren Aufenthalt keine Suite für alle Nächte frei. Wir melden uns, falls eine frei wird.",
        "ja": "申し訳ございません。ご滞在中すべての日程で空いているスイートがございません。空きが出ましたらご連絡します。"},
    "charged": {
        "en": "Done: {item} is confirmed and {price} has been added to your bill (ref {ref}).",
        "es": "Hecho: {item} está confirmada y se han añadido {price} a su cuenta (ref. {ref}).",
        "fr": "C'est fait : {item} est confirmé et {price} ont été ajoutés à votre note (réf. {ref}).",
        "de": "Erledigt: {item} ist bestätigt und {price} wurden Ihrer Rechnung hinzugefügt (Ref. {ref}).",
        "ja": "{item}を承りました。{price}をご請求に追加しました（番号 {ref}）。"},
    "no_charge": {
        "en": "No problem, nothing has been booked or charged. If you would like it, just reply YES.",
        "es": "Sin problema, no hemos reservado ni cobrado nada. Si lo desea, responda SÍ.",
        "fr": "Pas de souci, rien n'a été réservé ni facturé. Si vous le souhaitez, répondez simplement OUI.",
        "de": "Kein Problem, es wurde nichts gebucht oder berechnet. Wenn Sie möchten, antworten Sie einfach mit JA.",
        "ja": "承知しました。予約や請求は行っておりません。ご希望の際は「はい」とご返信ください。"},
    "recovery": {
        "en": "I am very sorry about this. We have added a {price} credit to your bill as an apology{fix}.",
        "es": "Lamento mucho lo ocurrido. Hemos añadido un crédito de {price} a su cuenta como disculpa{fix}.",
        "fr": "Je suis vraiment désolé. Nous avons ajouté un avoir de {price} sur votre note en guise d'excuse{fix}.",
        "de": "Das tut mir sehr leid. Wir haben Ihnen als Entschuldigung {price} auf Ihrer Rechnung gutgeschrieben{fix}.",
        "ja": "大変申し訳ございません。お詫びとして{price}をご請求額から差し引きました{fix}。"},
    "fix": {"en": " and asked our {dept} team to put it right (ref {ref})",
            "es": " y hemos pedido a nuestro equipo de {dept} que lo solucione (ref. {ref})",
            "fr": " et demandé à notre équipe {dept} de régler le problème (réf. {ref})",
            "de": " und unser Team {dept} gebeten, das zu beheben (Ref. {ref})",
            "ja": "。{dept}が対応いたします（番号 {ref}）"},
    "manager": {
        "en": "I am very sorry about this. I have passed your message to our duty manager, who will contact you within the hour to make this right.",
        "es": "Lamento mucho lo ocurrido. He pasado su mensaje a nuestro director de guardia, que se pondrá en contacto con usted en menos de una hora.",
        "fr": "Je suis vraiment désolé. J'ai transmis votre message à notre directeur de service, qui vous contactera dans l'heure.",
        "de": "Das tut mir sehr leid. Ich habe Ihre Nachricht an unseren diensthabenden Manager weitergegeben, der sich innerhalb einer Stunde bei Ihnen meldet.",
        "ja": "大変申し訳ございません。当直マネージャーに連絡いたしました。1時間以内にご連絡いたします。"},
    "handoff": {
        "en": "Thank you. I have passed your request to our {dept} team, who will reply to you shortly.",
        "es": "Gracias. He pasado su solicitud a nuestro equipo de {dept}, que le responderá en breve.",
        "fr": "Merci. J'ai transmis votre demande à notre équipe {dept}, qui vous répondra très vite.",
        "de": "Danke. Ich habe Ihre Anfrage an unser Team {dept} weitergegeben, das sich in Kürze bei Ihnen meldet.",
        "ja": "ありがとうございます。{dept}にお繋ぎしました。まもなくご連絡いたします。"},
    "safety": {
        "en": "We have alerted our duty manager and security, and staff are on their way to you now. If anyone is in danger, call 112.",
        "es": "Hemos avisado al director de guardia y a seguridad; el personal va de camino. Si alguien está en peligro, llame al 112.",
        "fr": "Nous avons prévenu le directeur de service et la sécurité ; le personnel arrive. Si quelqu'un est en danger, appelez le 112.",
        "de": "Wir haben den diensthabenden Manager und die Sicherheit alarmiert, das Personal ist unterwegs. Wenn jemand in Gefahr ist, rufen Sie die 112.",
        "ja": "当直マネージャーと警備に連絡し、スタッフが向かっています。危険な場合は112に電話してください。"},
    "charge_pending": {
        "en": "Thank you. {item} for {price} needs our duty manager's approval first; nothing has been charged yet and we will confirm shortly.",
        "es": "Gracias. {item} por {price} necesita primero la aprobación de nuestro director de guardia; aún no hemos cobrado nada y se lo confirmaremos en breve.",
        "fr": "Merci. {item} pour {price} doit d'abord être approuvé par notre directeur de service ; rien n'a encore été facturé et nous vous confirmerons très vite.",
        "de": "Danke. {item} für {price} muss zuerst unser diensthabender Manager genehmigen; es wurde noch nichts berechnet, wir bestätigen in Kürze.",
        "ja": "ありがとうございます。{price}の{item}は当直マネージャーの承認が必要です。まだご請求はしておりません。まもなくご連絡いたします。"},
    "manager_followup": {
        "en": "Our duty manager has approved a {price} credit to your bill as an apology. Thank you for your patience.",
        "es": "Nuestro director de guardia ha aprobado un crédito de {price} en su cuenta como disculpa. Gracias por su paciencia.",
        "fr": "Notre directeur de service a approuvé un avoir de {price} sur votre note en guise d'excuse. Merci de votre patience.",
        "de": "Unser diensthabender Manager hat eine Gutschrift von {price} auf Ihrer Rechnung als Entschuldigung genehmigt. Vielen Dank für Ihre Geduld.",
        "ja": "当直マネージャーが、お詫びとして{price}の返金を承認しました。ご理解いただきありがとうございます。"},
}


def say(key: str, lang: str, **kw) -> str:
    return T[key][lang].format(**kw)


def greet(guest: str, lang: str) -> str:
    first, last = guest.split()[0], guest.split()[-1]
    return say("greet", lang, name=last if lang == "ja" else first)
