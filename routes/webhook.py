from flask import Blueprint, jsonify, request

from config import ADMIN_NUMBER, VERIFY_TOKEN
from models import EstadoGlobal, Usuario, db
from services.whatsapp import enviar_botones, enviar_mensaje

webhook_bp = Blueprint("webhook", __name__)

ASOCIACIONES = [
    "ASOCABA",
    "ASDECCA",
    "ACODESILLA",
    "ASDESILLA",
    "ASDECALDAS",
    "CRINES",
    "CABAQUIN",
    "ASOCCIDENTE",
    "CABALGAR",
    "ASOCABALLOS",
    "ASOPASO",
    "CASCO",
    "FEDEQUINAS",
]

PUNTOS_REGULAR = [10, 8, 6, 4, 2]
PUNTOS_ESPECIAL = [14, 12, 10, 8, 6, 4, 2]


@webhook_bp.route("/webhook", methods=["GET"])
def verificar():
    if request.args.get("hub.verify_token") == VERIFY_TOKEN:
        return request.args.get("hub.challenge"), 200
    return "Error", 403


@webhook_bp.route("/webhook", methods=["POST"])
def webhook():
    body = request.get_json()
    try:
        value = body["entry"][0]["changes"][0]["value"]
        if "messages" in value:
            message = value["messages"][0]
            msg_from = message["from"]

            if message["type"] == "interactive":
                msg_input = message["interactive"]["button_reply"]["title"]
                msg_id = message["interactive"]["button_reply"]["id"]
            else:
                msg_input = message.get("text", {}).get("body", "").strip()
                msg_id = msg_input.lower()

            user = Usuario.query.filter_by(telefono=msg_from).first()
            if not user:
                user = Usuario(telefono=msg_from)
                db.session.add(user)
                db.session.commit()

            estado = EstadoGlobal.query.first()

            if msg_from == ADMIN_NUMBER and msg_id.startswith("admin"):
                if msg_id.startswith("admin ascender"):
                    tel_vip = msg_input[14:].strip()
                    u_vip = Usuario.query.filter_by(telefono=tel_vip).first()
                    if u_vip:
                        u_vip.rol = "caballista"
                        db.session.commit()
                        enviar_mensaje(
                            tel_vip,
                            "🌟 *¡FELICIDADES!* 🌟\nTu cuenta ha sido ascendida a **CABALLISTA VIP**.\nA partir de ahora, todos tus puntos se multiplicarán x2.",
                        )
                        enviar_mensaje(
                            msg_from,
                            f"✅ Usuario {tel_vip} ascendido a CABALLISTA.",
                        )
                    else:
                        enviar_mensaje(msg_from, "❌ Usuario no encontrado.")
                    return jsonify({"status": "success"}), 200

                elif msg_id.startswith("admin abrir regular") or msg_id.startswith(
                    "admin abrir especial"
                ):
                    partes = msg_input.split(" ", 3)
                    if len(partes) < 4:
                        enviar_mensaje(
                            msg_from,
                            "⚠️ Usa: admin abrir [regular/especial] [Nombre de Categoría]",
                        )
                        return jsonify({"status": "success"}), 200

                    tipo = partes[2].lower()
                    categoria = partes[3]
                    estado.tipo_competencia = tipo
                    estado.categoria_activa = categoria
                    estado.apuestas_abiertas = True
                    db.session.commit()

                    req_nums = 5 if tipo == "regular" else 7
                    mensaje_cast = (
                        "🏆 *¡COMPETENCIA ABIERTA!*\n\n🐎 *"
                        f"{categoria}"
                        "*\n\nEnvía tu pronóstico escribiendo **SOLO LOS NÚMEROS** de las paletas separados por comas. "
                        f"Prepara **{req_nums} posiciones**.\n\n👉 Ejemplo: "
                    )
                    mensaje_cast += (
                        "14, 5, 22, 8, 1"
                        if tipo == "regular"
                        else "14, 5, 22, 8, 1, 9, 11"
                    )

                    registrados = Usuario.query.filter(
                        Usuario.paso_actual.in_(
                            ["esperando", "recibiendo_prediccion", "finalizado"]
                        )
                    ).all()
                    for registro in registrados:
                        registro.paso_actual = "recibiendo_prediccion"
                        registro.prediccion_actual = ""
                        enviar_mensaje(registro.telefono, mensaje_cast)
                    db.session.commit()
                    enviar_mensaje(
                        msg_from,
                        f"✅ Abierta: {categoria} ({tipo}). Notificados: {len(registrados)} usuarios.",
                    )
                    return jsonify({"status": "success"}), 200

                elif msg_id == "admin cerrar":
                    estado.apuestas_abiertas = False
                    db.session.commit()
                    enviar_mensaje(msg_from, "🔒 Apuestas cerradas correctamente.")

                    usuarios_activos = Usuario.query.filter_by(
                        paso_actual="recibiendo_prediccion"
                    ).all()
                    for usuario_activo in usuarios_activos:
                        enviar_mensaje(
                            usuario_activo.telefono,
                            "🔒 La pista se ha cerrado. Ya no se reciben más pronósticos para esta categoría. ¡Atento a los resultados oficiales!",
                        )
                    return jsonify({"status": "success"}), 200

                elif msg_id.startswith("admin veredicto"):
                    res_oficial = msg_input[15:].strip().split(",")
                    res_oficial = [resultado.strip() for resultado in res_oficial]

                    tabla_puntos = (
                        PUNTOS_REGULAR
                        if estado.tipo_competencia == "regular"
                        else PUNTOS_ESPECIAL
                    )
                    participantes = Usuario.query.filter(
                        Usuario.prediccion_actual.isnot(None),
                        Usuario.prediccion_actual != "",
                    ).all()

                    for participante in participantes:
                        pred_usuario = [
                            pred.strip()
                            for pred in participante.prediccion_actual.split(",")
                        ]
                        puntos_ganados = 0

                        for i in range(
                            min(
                                len(pred_usuario),
                                len(res_oficial),
                                len(tabla_puntos),
                            )
                        ):
                            if pred_usuario[i] == res_oficial[i]:
                                puntos_ganados += tabla_puntos[i]

                        if participante.rol == "caballista":
                            puntos_ganados *= 2

                        participante.puntos_ronda = puntos_ganados
                        participante.puntos_totales += puntos_ganados
                        participante.prediccion_actual = ""
                        participante.paso_actual = "esperando"

                        enviar_mensaje(
                            participante.telefono,
                            f"🏁 *RESULTADOS OFICIALES*\nCategoría: {estado.categoria_activa}\n\n🏆 Obtuviste: *{puntos_ganados} pts* en esta ronda.\nTu acumulado total es: *{participante.puntos_totales} pts*.\n\nRol actual: {participante.rol.upper()}",
                        )

                    db.session.commit()
                    enviar_mensaje(
                        msg_from,
                        f"✅ Veredicto aplicado. Puntos calculados para {len(participantes)} usuarios participantes.",
                    )
                    return jsonify({"status": "success"}), 200

                elif msg_id.startswith("admin trivia"):
                    try:
                        umbral = int(msg_input[12:].strip())
                        elegibles = Usuario.query.filter(
                            Usuario.puntos_totales >= umbral
                        ).all()

                        for elegible in elegibles:
                            elegible.paso_actual = "trivia_q1"
                            elegible.trivia_correctas = 0
                            enviar_botones(
                                elegible.telefono,
                                "🧠 *¡TRIVIA DE EXPERTOS!*\nTe ganaste el derecho a participar.\n\nPregunta 1: ¿Cuál es el andar característico que posee 4 tiempos isócronos?",
                                [
                                    ("t1_fino", "Paso Fino"),
                                    ("t1_trocha", "Trocha"),
                                    ("t1_trote", "Trote"),
                                ],
                            )
                        db.session.commit()

                        enviar_mensaje(
                            msg_from,
                            f"✅ Trivia lanzada exitosamente a {len(elegibles)} usuarios que cumplen el requisito de {umbral} o más puntos.",
                        )
                    except Exception:
                        enviar_mensaje(
                            msg_from,
                            "⚠️ Error. Usa el comando así: admin trivia [puntos_minimos] (Ejemplo: admin trivia 20)",
                        )
                    return jsonify({"status": "success"}), 200

            if not user.acepto_terminos:
                if msg_id == "btn_acepto":
                    user.acepto_terminos = True
                    user.paso_actual = "paso_2_nombre"
                    db.session.commit()
                    enviar_mensaje(msg_from, "✅ ¡Aceptado!\n\n1️⃣ ¿Cuál es tu *Nombre Completo*?")
                else:
                    enviar_botones(
                        msg_from,
                        "¡Bienvenido a la Feria! 🐴\nPor favor, acepta los Términos y Condiciones:",
                        [("btn_acepto", "ACEPTO"), ("btn_no", "NO ACEPTO")],
                    )

            elif user.paso_actual == "paso_2_nombre":
                user.nombre = msg_input
                user.paso_actual = "paso_3_cedula"
                db.session.commit()
                enviar_mensaje(
                    msg_from,
                    f"Mucho gusto, {user.nombre}.\n\n2️⃣ Ingresa tu *Cédula*:",
                )

            elif user.paso_actual == "paso_3_cedula":
                user.cedula = msg_input
                user.paso_actual = "paso_4_criador"
                db.session.commit()
                enviar_botones(msg_from, "3️⃣ ¿Eres criador?", [("btn_si", "SÍ"), ("btn_no", "NO")])

            elif user.paso_actual == "paso_4_criador":
                if msg_id == "btn_si":
                    user.es_criador = "Sí"
                    user.paso_actual = "paso_5_buscar_asoc"
                    db.session.commit()
                    enviar_mensaje(
                        msg_from,
                        "4️⃣ Escribe las iniciales de tu Asociación (Ej: asd):",
                    )
                else:
                    user.es_criador = "No"
                    user.paso_actual = "esperando"
                    db.session.commit()
                    enviar_mensaje(
                        msg_from,
                        "Registro listo como Aficionado. 🏇\nSerás notificado cuando el administrador inicie la competencia.",
                    )

            elif user.paso_actual == "paso_5_buscar_asoc":
                query = msg_input.upper()
                resultados = [asoc for asoc in ASOCIACIONES if query in asoc]
                if resultados:
                    botones = [(resultado, resultado) for resultado in resultados[:3]]
                    user.paso_actual = "paso_5_confirmar_asoc"
                    db.session.commit()
                    enviar_botones(msg_from, "Confirma tu asociación:", botones)
                else:
                    enviar_mensaje(
                        msg_from, f"No encontré '{msg_input}'. Intenta otra vez:"
                    )

            elif user.paso_actual == "paso_5_confirmar_asoc":
                user.asociacion = msg_input
                user.paso_actual = "paso_6_criadero"
                db.session.commit()
                enviar_mensaje(
                    msg_from,
                    "✅ Registrada.\n\n5️⃣ ¿Cuál es el nombre de tu *Criadero*?",
                )

            elif user.paso_actual == "paso_6_criadero":
                user.nombre_criadero = msg_input
                user.paso_actual = "esperando"
                db.session.commit()
                enviar_mensaje(
                    msg_from, "Registro oficial listo. 🎉\nQuedas a la espera del llamado a pista."
                )

            elif user.paso_actual == "recibiendo_prediccion":
                if not estado.apuestas_abiertas:
                    enviar_mensaje(msg_from, "Las apuestas para esta categoría ya fueron cerradas. 🔒")
                else:
                    nums = [numero.strip() for numero in msg_input.split(",")]
                    largo_req = 5 if estado.tipo_competencia == "regular" else 7
                    if len(nums) != largo_req or not all(numero.isdigit() for numero in nums):
                        ejemplo = ", 6, 7" if largo_req == 7 else ""
                        enviar_mensaje(
                            msg_from,
                            f"⚠️ Error de formato.\nDebes enviar exactamente **{largo_req} números** separados por comas.\nEjemplo: 1, 2, 3, 4, 5{ejemplo}",
                        )
                    else:
                        user.prediccion_actual = msg_input
                        user.paso_actual = "esperando"
                        db.session.commit()
                        enviar_mensaje(
                            msg_from, "✅ ¡Pronóstico recibido y asegurado! Mucha suerte."
                        )

            elif user.paso_actual == "trivia_q1":
                if msg_id == "t1_fino":
                    user.trivia_correctas += 1
                user.paso_actual = "trivia_q2"
                db.session.commit()
                enviar_botones(
                    msg_from,
                    "Pregunta 2: ¿De qué color es la cinta otorgada al Primer Puesto?",
                    [("t2_azul", "Azul"), ("t2_roja", "Roja"), ("t2_verde", "Verde")],
                )

            elif user.paso_actual == "trivia_q2":
                if msg_id == "t2_azul":
                    user.trivia_correctas += 1
                user.paso_actual = "trivia_q3"
                db.session.commit()
                enviar_botones(
                    msg_from,
                    "Pregunta 3: ¿Qué andar se ejecuta en dos tiempos por diagonales?",
                    [
                        ("t3_trocha", "Trocha"),
                        ("t3_trote", "Trote"),
                        ("t3_fino", "Paso Fino"),
                    ],
                )

            elif user.paso_actual == "trivia_q3":
                if msg_id == "t3_trocha":
                    user.trivia_correctas += 1

                ganador = False
                puntos_extra = 0

                if user.rol == "aficionado" and user.trivia_correctas == 3:
                    ganador = True
                    puntos_extra = 10
                elif user.rol == "caballista" and user.trivia_correctas >= 2:
                    ganador = True
                    puntos_extra = 20

                user.paso_actual = "esperando"
                if ganador:
                    user.puntos_totales += puntos_extra
                    enviar_mensaje(
                        msg_from,
                        f"🎉 ¡EXCELENTE!\nAcertaste {user.trivia_correctas}/3 preguntas.\nComo eres *{user.rol.upper()}*, ganaste *+{puntos_extra} pts*.\n\nTotal acumulado: {user.puntos_totales} pts.",
                    )
                else:
                    enviar_mensaje(
                        msg_from,
                        f"Lo siento, acertaste {user.trivia_correctas}/3.\nLa regla para tu nivel ({user.rol.upper()}) requiere mayor precisión. No sumas puntos extra esta vez.",
                    )
                db.session.commit()

            elif user.paso_actual == "esperando" and msg_from != ADMIN_NUMBER:
                enviar_mensaje(
                    msg_from,
                    "🐴 Estás en la gradería. Espera a que el anunciador abra una categoría o envíe una trivia.",
                )

        return jsonify({"status": "success"}), 200
    except Exception as error:
        print(f"❌ ERROR CRÍTICO: {error}", flush=True)
        return jsonify({"status": "error"}), 500
