import os
import json
import random
import urllib.request
import xml.etree.ElementTree as ET
import vk_api
import urllib.error
import urllib.parse
import sqlite3

from dotenv import load_dotenv
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor

load_dotenv()

TOKEN = os.getenv("VK_GROUP_TOKEN")
GROUP_ID = int(os.getenv("VK_GROUP_ID", 0))
PHOTO_ATTACHMENT = os.getenv("VK_PHOTO_ATTACHMENT", "photo-241970633_456239018").strip()
VIDEO_ATTACHMENT = os.getenv("VK_VIDEO_ATTACHMENT", "video-22822305_456239124").strip()
JOBS_URL = "https://jobicy.com/api/v2/remote-jobs"
JOBS_CACHE = {}
CBR_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
DB_PATH = "notes.sqlite3"

def init_db():
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, user_id INTEGER, text TEXT)"
        )

def add_note(user_id, text):
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute("INSERT INTO notes (user_id, text) VALUES (?, ?)", (user_id, text))

def list_notes(user_id):
    with sqlite3.connect(DB_PATH) as connection:
        rows = connection.execute("SELECT text FROM notes WHERE user_id = ? ORDER BY id DESC LIMIT 5", (user_id,)).fetchall()
        return "\n".join(f"{index + 1}. {row[0]}" for index, row in enumerate(rows)) or "Заметок пока нет."

QUESTIONS = [
    ("Как звали деревянного мальчика, которого выстругал папа Карло?", "Буратино"),
    ("Какой овощ тянули Дед, Бабка, Внучка, Жучка, Кошка и Мышка?", "репка"),
    ("Что потеряла Золушка на балу?", "туфелька"),
    ("Какого цвета шапочка у девочки из знаменитой сказки?", "красный"),
    ("Кто в сказке искал смелость, сердце и мозги у правителя Изумрудного города?", "лев, дровосек и пугало")
]
GAMES = {}

ANSWERS = {
    "profile": "Профиль появится позже. Сейчас вы тестировщик бота.",
    "tasks": "Задание: добавьте еще одну кнопку.",
    "help": "Нажимайте кнопки, пишите 'старт', 'вакансии python' или 'курсы'.",
}

def send_message(vk, peer_id, text, attachment=None):
    params = {"peer_id": peer_id, "message": text, "random_id": random.randint(1, 2_147_483_647)}
    if attachment:
        params["attachment"] = attachment
    vk.messages.send(**params)

def find_jobs(text):
    text = text.strip()
    if len(text) < 2:
        return "После команды напиши поисковую фразу из двух или более символов."

    cache_key = text.lower()
    if cache_key in JOBS_CACHE:
        return JOBS_CACHE[cache_key]

    query = urllib.parse.urlencode({"count": 3, "tag": text})
    with urllib.request.urlopen(f"{JOBS_URL}?{query}", timeout=15) as response:
        data = json.loads(response.read().decode("utf-8"))

    jobs = data.get("jobs", [])
    if not jobs:
        return "По вашему запросу ничего не найдено."

    lines = []
    for job in jobs: # Исправлено: добавлен цикл перебора
        location = job.get("jobGeo") or "местоположение не указано"
        level = job.get("jobLevel") or "уровень не указан"
        lines.append(
            f"{job['jobTitle']} - {job['companyName']}\n"
            f"{location}\n{level}\n{job['url']}\nИсточник: Jobicy"
        )
    answer = "\n\n".join(lines)

    JOBS_CACHE[cache_key] = answer
    return answer

def send_message(vk, peer_id, text, keyboard=None):
    params = {
        "peer_id": peer_id,
        "message": text[:3500], # Ограничение VK
        "random_id": random.randint(1, 2_147_483_647),
    }
    if keyboard:
        params["keyboard"] = keyboard
    vk.messages.send(**params)

def start_game(user_id):
    GAMES[user_id] = {"step": 0, "score": 0}
    return QUESTIONS[0][0]

def answer_quiz(user_id, text):
    game = GAMES.get(user_id)
    if game is None:
        return "Напиши: старт"

    question, right_answer = QUESTIONS[game["step"]]

    # ИСПРАВЛЕНИЕ: приводим к нижнему регистру и ответ пользователя, и эталон
    if text.strip().lower() == right_answer.lower():
        game["score"] += 1

    game["step"] += 1
    if game["step"] >= len(QUESTIONS):
        score = game["score"]
        del GAMES[user_id]
        return f"Игра окончена. Счёт: {score}/{len(QUESTIONS)}"

    return QUESTIONS[game["step"]][0]

def make_keyboard():
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button("Профиль", color=VkKeyboardColor.PRIMARY, payload={"cmd": "profile"})
    keyboard.add_button("Курсы", color=VkKeyboardColor.POSITIVE, payload={"cmd": "rates"})
    keyboard.add_line()
    keyboard.add_button("Задания", color=VkKeyboardColor.SECONDARY, payload={"cmd": "tasks"})
    keyboard.add_button("Помощь", color=VkKeyboardColor.NEGATIVE, payload={"cmd": "help"})
    keyboard.add_button("Вакансии", color=VkKeyboardColor.POSITIVE, payload={"cmd": "find_jobs"})
    keyboard.add_button("Фото", color=VkKeyboardColor.SECONDARY, payload={"cmd": "PHOTO_ATTACHMENT"})
    keyboard.add_button("Видео", color=VkKeyboardColor.SECONDARY, payload={"cmd": "VIDEO_ATTACHMENT"})
    keyboard = VkKeyboard(one_time=False)
    keyboard.add_button("Добавить заметку", color=VkKeyboardColor.PRIMARY)
    keyboard.add_button("Мои заметки", color=VkKeyboardColor.SECONDARY)
    keyboard.add_line()
    keyboard.add_button("Удалить заметку", color=VkKeyboardColor.NEGATIVE)
    return keyboard.get_keyboard()

def load_rates():
    with urllib.request.urlopen(CBR_URL, timeout=10) as response:
        xml_data = response.read()

    root = ET.fromstring(xml_data)
    rates = {}
    for valute in root.findall("Valute"):
        code = valute.findtext("CharCode")
        name = valute.findtext("Name")
        nominal = valute.findtext("Nominal")
        value = valute.findtext("Value")
        rates[code] = f"{nominal} {name}: {value} руб."
    return rates

def get_command(message):
    payload = message.get("payload")
    if payload:
        return json.loads(payload).get("cmd", "")
    return message.get("text", "").strip().lower()

def main():
    init_db()
    if not TOKEN or not GROUP_ID:
        raise RuntimeError("Заполните VK_GROUP_TOKEN и VK_GROUP_ID в .env")

    vk_session = vk_api.VkApi(token=TOKEN)
    vk = vk_session.get_api()
    longpoll = VkBotLongPoll(vk_session, GROUP_ID)

    print("Бот запущен и слушает сообщения...")

    # ОДИН цикл для всех команд
    for event in longpoll.listen():
        if event.type == VkBotEventType.MESSAGE_NEW:
            message = event.object.message
            text = message.get("text", "").strip()
            if text.lower().startwith("заметка "):
                add_note(message["form_id"], text[8:])
                answer = "Заметка сохранена."
            elif text.lower() == "мои заметки":
                answer = list_notes(message["from_id"])
            else:
                answer = "Команды: заметка купить тетрадь, мои заметки"
            send_message(vk, message["peer_id"], answer)
        if event.type == VkBotEventType.MESSAGE_NEW:
            message = event.object.message
            text = message.get("text", "").strip().lower()
            if text == "фото":
                if PHOTO_ATTACHMENT:
                    send_message(vk, message["peer_id"], "Вот фото.", attachment=PHOTO_ATTACHMENT)
                else:
                    send_message(vk, message["peer_id"], "Добавь VK_PHOTO_ATTACHMENT=photoOWNER_ID_MEDIA_ID в .env")
            elif text == "видео":
                send_message(vk, message["peer_id"], "Вот видео", attachment=VIDEO_ATTACHMENT)
            else:
                send_message(vk, message["peer_id"], "Команды: фото, видео")
        if event.type != VkBotEventType.MESSAGE_NEW:
            continue

        message = event.object.message
        peer_id = message["peer_id"]
        from_id = message["from_id"]
        text = message.get("text", "").strip()
        command = get_command(message)

        # 1. Проверяем команду Старт (вне зависимости от того, играет он или нет)
        if text.lower() == "старт":
            answer = start_game(from_id)
            send_message(vk, peer_id, answer, keyboard=make_keyboard())
            continue

        # 2. Если пользователь сейчас в игре - все его сообщения летят в квиз
        if from_id in GAMES:
            answer = answer_quiz(from_id, text)
            send_message(vk, peer_id, answer, keyboard=make_keyboard())
            continue

        # 3. Обработка остальных команд
        if text.lower().startswith("вакансии "):
            try:
                answer = find_jobs(text[9:])
            except urllib.error.HTTPError as error:
                answer = f"API вакансий вернул HTTP {error.code}. Попробуй ещё раз позже."
            except urllib.error.URLError:
                answer = "Не получилось подключиться к API вакансий. Проверь интернет."

        elif command in ("rates", "usd", "eur", "cny", "gbp", "jpy", "kzt"):
            try:
                rates = load_rates()
                if command == "rates":
                    answer = (
                            rates.get("USD", "") + "\n" +
                            rates.get("EUR", "") + "\n" +
                            rates.get("CNY", "") + "\n" +
                            rates.get("GBP", "") + "\n" +
                            rates.get("JPY", "") + "\n" +
                            rates.get("KZT", "")
                    )
                else:
                    answer = rates.get(command.upper(), "Валюта не найдена")
            except Exception as error:
                answer = f"Не могу получить данные с сайта ЦБ. {error}"

        else:
            answer = ANSWERS.get(command, "Неизвестная команда. Напишите 'старт' для игры или нажмите кнопку.")

        send_message(vk, peer_id, answer, keyboard=make_keyboard())

if __name__ == "__main__":
    main()

