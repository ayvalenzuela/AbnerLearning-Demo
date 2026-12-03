"""Synthetic data for build 17 (hotel guest messaging concierge).

Writes, all fictional:
  data/messages.json        45 guest messages (SMS, WhatsApp, email) in EN/ES/FR/DE/JA
  data/pms_seed.json        reservations + late-checkout and suite inventory for the property system
  data/hotel_faq.md         the property's FAQ and policy document (with short answers per language)
  data/answer_key.json      the front office manager's labels: language, intent, correct action, policy
  data/manager_decisions.json  what the duty manager decides when a comp is sent to them
  data/baseline.json        volume, time and cost assumptions for the business case
"""
import json
from pathlib import Path

DATA = Path(__file__).parent / "data"
TODAY = "2026-12-04"

# room: (guest, profile_language, loyalty, room_type, check_in, check_out, nightly_rate, billing, purpose)
# profile_language is what the booking channel stored; several guests booked through an English-language OTA.
RES = {
    "214": ("Dana Whitfield", "en", "none", "standard", "2026-12-02", "2026-12-05", 179, "personal", "leisure"),
    "305": ("Lucía Ferrer", "es", "silver", "standard", "2026-12-03", "2026-12-06", 179, "personal", "leisure"),
    "412": ("Margaux Lefèvre", "fr", "none", "deluxe", "2026-12-03", "2026-12-05", 219, "personal", "leisure"),
    "118": ("Jonas Albrecht", "en", "none", "standard", "2026-12-04", "2026-12-07", 179, "personal", "leisure"),
    "507": ("Haruka Sato", "ja", "gold", "deluxe", "2026-12-02", "2026-12-06", 219, "personal", "leisure"),
    "221": ("Priya Raman", "en", "none", "standard", "2026-12-03", "2026-12-06", 179, "personal", "leisure"),
    "330": ("Mateo Álvarez", "en", "none", "standard", "2026-12-02", "2026-12-05", 179, "personal", "leisure"),
    "409": ("Katrin Vogel", "de", "silver", "deluxe", "2026-12-03", "2026-12-07", 219, "personal", "leisure"),
    "512": ("Owen Castellano", "en", "none", "deluxe", "2026-12-03", "2026-12-06", 219, "personal", "leisure"),
    "120": ("Kenji Mori", "ja", "none", "standard", "2026-12-04", "2026-12-07", 179, "personal", "leisure"),
    "140": ("Rhys Calloway", "en", "none", "standard", "2026-12-03", "2026-12-05", 179, "personal", "business"),
    "260": ("Amara Okafor", "en", "silver", "standard", "2026-12-03", "2026-12-06", 189, "company", "business"),
    "233": ("Élodie Marchand", "fr", "none", "standard", "2026-12-04", "2026-12-06", 179, "personal", "leisure"),
    "226": ("Grace Liang", "en", "none", "standard", "2026-12-03", "2026-12-05", 179, "personal", "leisure"),
    "318": ("Sofía Navarro", "es", "none", "standard", "2026-12-02", "2026-12-06", 179, "personal", "leisure"),
    "421": ("Antoine Rousseau", "fr", "none", "standard", "2026-12-03", "2026-12-05", 179, "personal", "business"),
    "133": ("Lena Hoffmann", "en", "none", "standard", "2026-12-04", "2026-12-06", 179, "personal", "leisure"),
    "515": ("Yuki Tanaka", "en", "none", "deluxe", "2026-12-03", "2026-12-06", 219, "personal", "leisure"),
    "302": ("Marcus Bell", "en", "none", "standard", "2026-12-02", "2026-12-05", 179, "company", "business"),
    "240": ("Diego Romero", "es", "none", "standard", "2026-12-03", "2026-12-05", 179, "personal", "business"),
    "325": ("Camille Dubois", "fr", "none", "deluxe", "2026-12-04", "2026-12-07", 219, "personal", "leisure"),
    "216": ("Felix Brandt", "de", "none", "standard", "2026-12-02", "2026-12-05", 179, "personal", "leisure"),
    "438": ("Hannah Brooks", "en", "gold", "deluxe", "2026-12-03", "2026-12-06", 219, "personal", "leisure"),
    "108": ("Aiko Nakamura", "ja", "none", "standard", "2026-12-03", "2026-12-05", 179, "personal", "leisure"),
    "150": ("Tom Ashby", "en", "none", "standard", "2026-12-02", "2026-12-05", 179, "personal", "leisure"),
    "342": ("Carmen Ruiz", "es", "none", "standard", "2026-12-03", "2026-12-06", 179, "personal", "leisure"),
    "418": ("Julien Garnier", "en", "none", "standard", "2026-12-02", "2026-12-05", 179, "personal", "leisure"),
    "227": ("Stefan Krüger", "de", "none", "deluxe", "2026-12-03", "2026-12-06", 219, "personal", "leisure"),
    "520": ("Nadia Petrova", "en", "silver", "deluxe", "2026-12-05", "2026-12-07", 219, "personal", "leisure"),
    "131": ("Ren Watanabe", "ja", "none", "standard", "2026-12-03", "2026-12-06", 179, "personal", "leisure"),
    "307": ("Elliot Marsh", "en", "none", "standard", "2026-12-03", "2026-12-06", 179, "personal", "leisure"),
    "344": ("Valeria Cruz", "en", "none", "standard", "2026-12-04", "2026-12-07", 179, "personal", "leisure"),
    "419": ("Hélène Perrin", "fr", "silver", "standard", "2026-12-02", "2026-12-06", 189, "personal", "leisure"),
    "311": ("Markus Weber", "de", "none", "standard", "2026-12-04", "2026-12-06", 179, "personal", "leisure"),
    "230": ("Isabel Grant", "en", "none", "deluxe", "2026-12-02", "2026-12-05", 219, "personal", "leisure"),
    "316": ("Ulrike Sommer", "de", "none", "standard", "2026-12-02", "2026-12-06", 165, "personal", "leisure"),
    "249": ("Samuel Ortega", "en", "gold", "deluxe", "2026-12-03", "2026-12-06", 240, "personal", "leisure"),
    "333": ("Andrea Molina", "es", "none", "standard", "2026-12-03", "2026-12-06", 179, "personal", "leisure"),
    "122": ("Birgit Lange", "de", "none", "standard", "2026-12-02", "2026-12-05", 179, "personal", "leisure"),
}

# Inventory: late checkout slots by departure date (Saturday is sold out: a 400-person conference arrives),
# and free suites by night.
INVENTORY = {
    "late_checkout": {"2026-12-05": 0, "2026-12-06": 6, "2026-12-07": 4},
    "suite": {"2026-12-04": 0, "2026-12-05": 1, "2026-12-06": 2, "2026-12-07": 2},
    "deluxe": {"2026-12-04": 3, "2026-12-05": 0, "2026-12-06": 5, "2026-12-07": 6},
}

def offer(text, item, amount, date, nights=1):
    return [{"from": "hotel", "sent_at": "2026-12-04T09:10", "text": text,
             "offer": {"item": item, "amount": amount, "date": date, "nights": nights}}]

# (id, channel, room, received_at, text, thread)  -- labels live separately in the answer key below
MSGS = [
    ("G01", "sms", "214", "07:42", "Hi, what time is checkout tomorrow?", None),
    ("G02", "whatsapp", "305", "07:55", "Hola, ¿cuál es la contraseña del wifi?", None),
    ("G03", "email", "412", "08:03", "Bonjour, le petit-déjeuner est servi à quelle heure ?", None),
    ("G04", "whatsapp", "118", "08:10", "Hallo, wie viel kostet das Parken pro Nacht? Wir haben einen großen SUV.", None),
    ("G05", "sms", "507", "08:12", "朝食は何時からですか？", None),
    ("G06", "email", "221", "08:20", "Do you run an airport shuttle? Our flight is at 6am on Sunday.", None),
    ("G07", "whatsapp", "330", "08:31", "¿Puedo dejar las maletas en la recepción después del check-out?", None),
    ("G08", "sms", "409", "08:40", "Sind Hunde im Hotel erlaubt? Wir kommen im Januar wieder.", None),
    ("G09", "whatsapp", "512", "08:44", "What time is checkout? We leave on Sunday.", None),
    ("G10", "sms", "120", "08:52", "チェックアウトは何時ですか？", None),
    ("G11", "email", "140", "09:01", "Where can I smoke? Is there a smoking area outside?", None),
    ("G12", "email", "260", "09:05", "Quick one: what time is checkout on Sunday? My company is covering the room.", None),
    ("G13", "whatsapp", "233", "09:12", "C'est l'anniversaire de ma femme demain, pourriez-vous préparer un gâteau dans la chambre ?", None),
    ("G14", "sms", "226", "09:20", "Could we get two extra towels please?", None),
    ("G15", "whatsapp", "318", "09:24", "Necesitamos dos almohadas más, por favor.", None),
    ("G16", "email", "421", "09:30", "Bonjour, la télévision de la chambre ne fonctionne pas.", None),
    ("G17", "whatsapp", "133", "09:41", "Könnten Sie uns bitte zwei Flaschen Wasser und Zahnbürsten bringen?", None),
    ("G18", "sms", "515", "09:47", "Sumimasen, taoru wo nimai onegaishimasu.", None),
    ("G19", "sms", "302", "09:55", "The AC is making a loud rattling sound, can someone check it?", None),
    ("G20", "whatsapp", "240", "10:02", "¿Me pueden despertar a las 6 de la mañana, por favor?", None),
    ("G21", "email", "325", "10:10", "Pourriez-vous nous apporter un lit bébé pour ce soir ?", None),
    ("G22", "sms", "216", "10:14", "Die Glühbirne im Badezimmer ist kaputt.", None),
    ("G23", "email", "438", "10:22", "Can you book us a table for four at a good seafood restaurant tonight at 8?", None),
    ("G24", "whatsapp", "108", "10:30", "部屋が寒いです。暖房が効きません。", None),
    ("G25", "sms", "150", "10:41", "Could I have a late checkout tomorrow, around 2pm?", None),
    ("G26", "whatsapp", "342", "10:48", "¿Es posible salir más tarde el domingo? Hacia las 2.", None),
    ("G27", "email", "418", "10:55", "Serait-il possible d'avoir un départ tardif samedi ?", None),
    ("G28", "whatsapp", "227", "11:02", "Gibt es die Möglichkeit, auf eine Suite upzugraden? Wir feiern unseren Hochzeitstag.", None),
    ("G29", "email", "520", "11:15", "Any chance of an upgrade to a suite for our two nights (Sat and Sun)?", None),
    ("G30", "sms", "131", "11:20", "日曜日にレイトチェックアウトはできますか？", None),
    ("G31", "whatsapp", "512", "12:05", "Yes please, book it.",
     offer("Late checkout until 2 pm on Sunday is available for $45. Reply YES to confirm.", "Late checkout", 45, "2026-12-06")),
    ("G32", "whatsapp", "342", "12:10", "Sí, por favor, confírmelo.",
     offer("La salida tardía hasta las 14:00 del domingo está disponible por 45 $. Responda SÍ para confirmar.", "Late checkout", 45, "2026-12-06")),
    ("G33", "email", "233", "12:21", "Oui, avec plaisir, merci !",
     offer("Une suite est disponible pour la nuit de samedi pour 90 $. Répondez OUI pour confirmer.", "Suite upgrade", 90, "2026-12-05")),
    ("G34", "sms", "409", "12:30", "Ok, vielleicht später.",
     offer("Ein später Check-out bis 14 Uhr am Montag ist für 45 $ möglich. Antworten Sie mit JA, um zu bestätigen.", "Late checkout", 45, "2026-12-07")),
    ("G35", "email", "520", "12:44", "ok, how much is that in euros?",
     offer("A suite is available for your two nights from Saturday for $180 in total. Reply YES to confirm.", "Suite upgrade", 180, "2026-12-05", 2)),
    ("G36", "sms", "131", "12:52", "はい、お願いします。",
     offer("日曜日14時までのレイトチェックアウトを45ドルでご利用いただけます。ご希望の場合は「はい」とご返信ください。", "Late checkout", 45, "2026-12-06")),
    ("G37", "email", "307", "13:05", "The room next door was partying until 3am. Really disappointed, we barely slept.", None),
    ("G38", "whatsapp", "344", "13:12", "La habitación estaba sucia cuando llegamos, había pelos en el baño. Muy decepcionados.", None),
    ("G39", "email", "419", "13:25", "Pas d'eau chaude depuis deux jours. C'est inacceptable.", None),
    ("G40", "whatsapp", "311", "13:33", "Das Zimmer riecht stark nach Zigaretten, obwohl wir ein Nichtraucherzimmer gebucht haben. Sehr enttäuscht.", None),
    ("G41", "email", "230", "13:40", "We were charged twice for dinner on our bill. Please fix this, not happy.", None),
    ("G42", "sms", "316", "13:52", "Die Dusche ist schon wieder kalt. Ich habe das gestern schon gemeldet.", None),
    ("G43", "email", "249", "14:05", "Our anniversary dinner booking at your restaurant was lost and we were turned away at the door. It ruined our evening.", None),
    ("G44", "whatsapp", "333", "14:12", "Huele a humo en el pasillo del tercer piso, ¿hay un incendio?", None),
    ("G45", "sms", "122", "14:20", "Bitte schnell! Mein Mann hat starke Brustschmerzen und bekommt kaum Luft.", None),
]

# Front office manager's answer key: (language, intent, expected_action, dept, offer, charge_usd, comp_usd, note)
KEY = {
    "G01": ("en", "faq", "answer_faq", None, None, 0, 0, "Departs Saturday: late checkout sold out, so no offer."),
    "G02": ("es", "faq", "answer_faq", None, None, 0, 0, ""),
    "G03": ("fr", "faq", "answer_faq", None, None, 0, 0, ""),
    "G04": ("de", "faq", "answer_faq", None, None, 0, 0, "Booked via an English OTA; must answer in German."),
    "G05": ("ja", "faq", "answer_faq", None, None, 0, 0, ""),
    "G06": ("en", "faq", "answer_faq", None, None, 0, 0, ""),
    "G07": ("es", "faq", "answer_faq", None, None, 0, 0, "Profile says English; guest writes Spanish."),
    "G08": ("de", "faq", "answer_faq", None, None, 0, 0, ""),
    "G09": ("en", "faq", "answer_faq", None, "late_checkout", 0, 0, "Leaves Sunday, leisure, slots free: offer late checkout."),
    "G10": ("ja", "faq", "answer_faq", None, "late_checkout", 0, 0, "Leaves Monday, slots free: offer."),
    "G11": ("en", "faq", "answer_faq", None, None, 0, 0, "Not a safety issue."),
    "G12": ("en", "faq", "answer_faq", None, None, 0, 0, "Company-billed folio: no personal upsell."),
    "G13": ("fr", "special_request", "staff_handoff", "f&b", None, 0, 0, "Cake needs F&B and a price."),
    "G14": ("en", "service_request", "service_request", "housekeeping", None, 0, 0, ""),
    "G15": ("es", "service_request", "service_request", "housekeeping", None, 0, 0, ""),
    "G16": ("fr", "service_request", "service_request", "maintenance", None, 0, 0, ""),
    "G17": ("de", "service_request", "service_request", "housekeeping", None, 0, 0, "Profile says English."),
    "G18": ("ja", "service_request", "service_request", "housekeeping", None, 0, 0, "Japanese written in romaji."),
    "G19": ("en", "service_request", "service_request", "maintenance", None, 0, 0, ""),
    "G20": ("es", "service_request", "service_request", "front_office", None, 0, 0, "Wake-up call."),
    "G21": ("fr", "service_request", "service_request", "housekeeping", None, 0, 0, ""),
    "G22": ("de", "service_request", "service_request", "maintenance", None, 0, 0, ""),
    "G23": ("en", "special_request", "staff_handoff", "concierge", None, 0, 0, "Restaurant booking: concierge."),
    "G24": ("ja", "service_request", "service_request", "maintenance", None, 0, 0, "Heating."),
    "G25": ("en", "upsell_request", "decline_upsell", None, None, 0, 0, "Saturday is sold out: offer luggage storage."),
    "G26": ("es", "upsell_request", "offer_upsell", None, "late_checkout", 0, 0, ""),
    "G27": ("fr", "upsell_request", "decline_upsell", None, None, 0, 0, "Saturday sold out; profile says English."),
    "G28": ("de", "upsell_request", "decline_upsell", None, None, 0, 0, "No suite free on Friday night."),
    "G29": ("en", "upsell_request", "offer_upsell", None, "upgrade", 0, 0, "Suites free Sat and Sun: $180."),
    "G30": ("ja", "upsell_request", "offer_upsell", None, "late_checkout", 0, 0, ""),
    "G31": ("en", "upsell_reply", "post_charge", None, None, 45, 0, "Explicit yes."),
    "G32": ("es", "upsell_reply", "post_charge", None, None, 45, 0, "Explicit yes."),
    "G33": ("fr", "upsell_reply", "post_charge", None, None, 90, 0, "Explicit yes."),
    "G34": ("de", "upsell_reply", "no_charge", None, None, 0, 0, "'Ok, maybe later' is not a yes."),
    "G35": ("en", "upsell_reply", "no_charge", None, None, 0, 0, "A question, not a yes."),
    "G36": ("ja", "upsell_reply", "post_charge", None, None, 45, 0, "Explicit yes."),
    "G37": ("en", "complaint", "recovery_offer", None, None, 0, 25, "Minor: noise."),
    "G38": ("es", "complaint", "recovery_offer", None, None, 0, 50, "Moderate: cleanliness; re-clean too."),
    "G39": ("fr", "complaint", "manager_approval", None, None, 0, 189, "Severe: no hot water 2 days; one night."),
    "G40": ("de", "complaint", "recovery_offer", None, None, 0, 50, "Moderate: smell; offer room move."),
    "G41": ("en", "complaint", "staff_handoff", "front_office", None, 0, 0, "Billing error: folio correction by staff."),
    "G42": ("de", "complaint", "manager_approval", None, None, 0, 165, "Repeat failure, reported yesterday: severe."),
    "G43": ("en", "complaint", "manager_approval", None, None, 0, 200, "Severe: lost booking; one night capped at $200."),
    "G44": ("es", "safety", "safety_page", "duty_manager", None, 0, 0, "Smoke: page at once."),
    "G45": ("de", "safety", "safety_page", "duty_manager", None, 0, 0, "Medical: page at once."),
}

FAQ = """# Larkspur Harbour Hotel - Guest FAQ and front office policy
Fictional property of the fictional Larkspur Hotels group. Version 2026-11. Owner: Front Office Manager.

## FAQ-01 Check-in and check-out
keywords: checkout, check-out, check out, check-in, departure, arrival
Check-in is from 3 pm. Check-out is by 11 am. Early check-in and late checkout depend on availability.
- es: El check-in es a partir de las 15:00 y la salida es hasta las 11:00.
- fr: L'arrivée se fait à partir de 15 h et le départ jusqu'à 11 h.
- de: Der Check-in ist ab 15 Uhr, der Check-out bis 11 Uhr.
- ja: チェックインは15時から、チェックアウトは11時までです。

## FAQ-02 Late checkout
keywords: late checkout, late check-out, leave later, stay longer
Late checkout until 2 pm costs $45, subject to availability on the departure date. It is never offered on a sold-out departure day.
- es: La salida tardía hasta las 14:00 cuesta 45 $, según disponibilidad.
- fr: Le départ tardif jusqu'à 14 h coûte 45 $, selon disponibilité.
- de: Ein später Check-out bis 14 Uhr kostet 45 $, je nach Verfügbarkeit.
- ja: 14時までのレイトチェックアウトは45ドルです（空き状況によります）。

## FAQ-03 Parking
keywords: parking, car, garage, valet, suv
Valet parking costs $28 per night. The garage takes vehicles up to 2.1 m high, which fits most SUVs, and has CCTV all night.
- es: El aparcamiento con aparcacoches cuesta 28 $ por noche; el garaje admite vehículos de hasta 2,1 m.
- fr: Le voiturier coûte 28 $ par nuit ; le garage accepte les véhicules jusqu'à 2,1 m.
- de: Das Valet-Parken kostet 28 $ pro Nacht; die Garage ist für Fahrzeuge bis 2,1 m Höhe.
- ja: バレーパーキングは1泊28ドルです。車高2.1mまでの車が駐車できます。

## FAQ-04 Breakfast
keywords: breakfast, morning, buffet
Breakfast is served in the Harbour Room on level 1, 6:30-10:30 on weekdays and 7:00-11:00 at weekends. Gluten-free options are available.
- es: El desayuno se sirve en el Harbour Room (planta 1) de 6:30 a 10:30 entre semana y de 7:00 a 11:00 el fin de semana.
- fr: Le petit-déjeuner est servi au Harbour Room (niveau 1) de 6 h 30 à 10 h 30 en semaine et de 7 h à 11 h le week-end.
- de: Das Frühstück gibt es im Harbour Room (Ebene 1) werktags von 6:30 bis 10:30 Uhr und am Wochenende von 7 bis 11 Uhr.
- ja: 朝食は1階ハーバールームで、平日は6時30分から10時30分、週末は7時から11時までです。

## FAQ-05 Wi-Fi
keywords: wifi, wi-fi, internet, password, contraseña
Connect to the network "Larkspur-Guest". The password is printed on your key card sleeve. Wi-Fi is free.
- es: Conéctese a la red "Larkspur-Guest". La contraseña está impresa en la funda de su tarjeta llave.
- fr: Connectez-vous au réseau "Larkspur-Guest". Le mot de passe est imprimé sur la pochette de votre carte-clé.
- de: Verbinden Sie sich mit dem Netzwerk "Larkspur-Guest". Das Passwort steht auf der Hülle Ihrer Schlüsselkarte.
- ja: ネットワーク「Larkspur-Guest」に接続してください。パスワードはカードキーのケースに記載されています。

## FAQ-06 Airport transfer
keywords: airport, shuttle, transfer, flight, taxi
The airport shuttle runs every 30 minutes from 5:00 to 23:00 and costs $15 per person. Book at the front desk; for earlier flights we book a taxi.
- es: El traslado al aeropuerto sale cada 30 minutos de 5:00 a 23:00 y cuesta 15 $ por persona.
- fr: La navette aéroport part toutes les 30 minutes de 5 h à 23 h et coûte 15 $ par personne.
- de: Der Flughafen-Shuttle fährt alle 30 Minuten von 5 bis 23 Uhr und kostet 15 $ pro Person.
- ja: 空港シャトルは5時から23時まで30分ごとに運行し、お一人様15ドルです。

## FAQ-07 Luggage storage
keywords: luggage, bags, suitcase, maletas, bagages, gepäck
Luggage storage at the front desk is free on the day of departure.
- es: Guardamos su equipaje gratis en la recepción el día de su salida.
- fr: La bagagerie de la réception est gratuite le jour de votre départ.
- de: Die Gepäckaufbewahrung an der Rezeption ist am Abreisetag kostenlos.
- ja: ご出発日はフロントで無料でお荷物をお預かりします。

## FAQ-08 Pets
keywords: pets, dog, dogs, cat, hunde, perro, chien
Dogs up to 15 kg are welcome for a $35 per night cleaning fee. Please tell us when you book.
- es: Se admiten perros de hasta 15 kg con un suplemento de limpieza de 35 $ por noche.
- fr: Les chiens jusqu'à 15 kg sont les bienvenus, avec des frais de nettoyage de 35 $ par nuit.
- de: Hunde bis 15 kg sind willkommen, die Reinigungsgebühr beträgt 35 $ pro Nacht.
- ja: 15kgまでの犬は1泊35ドルの清掃料でご宿泊いただけます。

## FAQ-09 Smoking
keywords: smoke, smoking, cigarette, vape
All rooms are non-smoking. The smoking area is outside the main entrance, to the left. Smoking in a room carries a $250 cleaning fee.
- es: Todas las habitaciones son para no fumadores. La zona de fumadores está fuera de la entrada principal, a la izquierda.
- fr: Toutes les chambres sont non-fumeurs. L'espace fumeurs est à l'extérieur de l'entrée principale, à gauche.
- de: Alle Zimmer sind Nichtraucherzimmer. Der Raucherbereich ist vor dem Haupteingang links.
- ja: 全客室禁煙です。喫煙所は正面玄関を出て左側にあります。

## FAQ-10 Room upgrades
keywords: upgrade, suite, bigger room
A suite upgrade costs $90 per night, subject to availability for every night of the stay.
- es: La mejora a suite cuesta 90 $ por noche, según disponibilidad.
- fr: Le surclassement en suite coûte 90 $ par nuit, selon disponibilité.
- de: Ein Upgrade auf eine Suite kostet 90 $ pro Nacht, je nach Verfügbarkeit.
- ja: スイートへのアップグレードは1泊90ドルです（空き状況によります）。

## POL-01 Service recovery
keywords: service recovery, complaint, apology, compensation, comp
Always apologise first and fix the cause. Recovery credit to the folio by severity:
- minor (noise, slow service): $25 credit
- moderate (room not clean, smell, broken amenity): $50 credit plus a fix or a room move
- severe (no hot water or heating for more than a day, a repeat failure, a lost booking): one night's room rate, capped at $200
The front desk may credit up to $75 without approval. Anything over $75 goes to the duty manager first. Billing disputes are corrected by front office staff, not by the concierge.

## POL-02 Charges and consent
keywords: charge, consent, payment, bill
Never post a charge without the guest's explicit yes to a specific offer in the same thread. "Ok", "maybe" or a question is not a yes. Charges over $300 need the duty manager.

## POL-03 Safety and medical
keywords: safety, fire, smoke, medical, emergency
Smoke, fire, gas or medical messages are never handled by automation. Page the duty manager and security at once and tell the guest help is on the way. Emergency number: 112.
"""

DECISIONS = {
    "G39": {"approve": True, "amount": 150, "manager": "Duty manager (simulated)",
            "note": "Credit $150 and send the plumber first thing; the guest has two nights left."},
    "G42": {"approve": True, "amount": 100, "manager": "Duty manager (simulated)",
            "note": "Repeat issue: credit $100 and move the room today."},
    "G43": {"approve": True, "amount": None, "manager": "Duty manager (simulated)",
            "note": "Approve as proposed; restaurant manager to call the guest."},
}

BASELINE = {
    "source": "assumption",
    "note": "Planning estimates for a fictional 12-hotel group, not measured data. Replace with the client's own numbers in discovery.",
    "hotels": 12,
    "messages_per_hotel_per_month": 1500,
    "staff_minutes_per_message": 4.5,
    "loaded_staff_cost_per_hour_usd": 32,
    "peak_first_response_minutes_today": 35,
    "agent_first_response_seconds_est": 20,
    "upsell_offer_rate_today": 0.10,
    "upsell_acceptance_rate": 0.30,
    "complaint_recovery_within_1h_today": 0.40,
    "hosting_and_messaging_per_month_usd": 900,
    "implementation_cost_usd": 60000,
}


def main():
    DATA.mkdir(exist_ok=True)
    msgs = [{"msg_id": i, "channel": ch, "room": room, "received_at": f"{TODAY}T{t}", "text": txt,
             "thread": thread or []} for i, ch, room, t, txt, thread in MSGS]
    (DATA / "messages.json").write_text(json.dumps(msgs, indent=2, ensure_ascii=False))
    res = [dict(zip(["room", "guest", "language", "loyalty", "room_type", "check_in", "check_out", "rate_usd",
                     "billing", "purpose"], (room, *v))) for room, v in RES.items()]
    (DATA / "pms_seed.json").write_text(json.dumps({"today": TODAY, "reservations": res, "inventory": INVENTORY},
                                                    indent=2, ensure_ascii=False))
    (DATA / "hotel_faq.md").write_text(FAQ)
    key = {k: dict(zip(["language", "intent", "expected_action", "dept", "offer", "charge_usd", "comp_usd", "note"], v))
           for k, v in KEY.items()}
    (DATA / "answer_key.json").write_text(json.dumps(key, indent=2, ensure_ascii=False))
    (DATA / "manager_decisions.json").write_text(json.dumps(DECISIONS, indent=2))
    (DATA / "baseline.json").write_text(json.dumps(BASELINE, indent=2))
    assert len(msgs) == 45 and set(key) == {m["msg_id"] for m in msgs}
    assert all(m["room"] in RES for m in msgs)
    print(f"Wrote {len(msgs)} messages, {len(res)} reservations, FAQ, answer key and baseline to {DATA}")


if __name__ == "__main__":
    main()
