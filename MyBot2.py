import os
import json
import random
import urllib.request
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from html.parser import HTMLParser

import vk_api
from dotenv import load_dotenv
from openpyxl import Workbook, load_workbook
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor
import sqlite3

load_dotenv()

QUOTES_URL = "http://quotes.toscrape.com/"
TOKEN = os.getenv("VK_GROUP_TOKEN")
GROUP_ID = int(os.getenv("VK_GROUP_ID", 0))
ADMIN_IDS = {int(value) for value in os.getenv("VK_ADMIN_IDS", "").split(",") if value.strip().isdigit()}
SUBSCRIBERS = set()
PHOTO_ATTACHMENT = os.getenv("VK_PHOTO_ATTACHMENT", "").strip()
VIDEO_ATTACHMENT = os.getenv("VK_VIDEO_ATTACHMENT", "").strip()
JOBS_URL = "https://jobicy.com/api/v2/remote-jobs"
JOBS_CACHE = {}
CBR_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
DB_PATH = "notes.sqlite3"
TASKS_FILE = Path("tasks.xlsx")


class QuoteParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.quotes = []
        self.current_text = ""
        self.reading_text = False
        self.reading_author = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "span" and attributes.get("class") == "text":
            self.reading_text = True
        elif tag == "small" and attributes.get("class") == "author":
            self.reading_author = True

    def handle_data(self, data):
        clean_data = data.strip()
        if not clean_data:
            return
        if self.reading_text:
            self.current_text = clean_data
        elif self.reading_author and self.current_text:
            self.quotes.append(f"{self.current_text}\n- {clean_data}")
            self.current_text = ""

    def handle_endtag(self, tag):
        if tag == "span":
            self.reading_text = False
        elif tag == "small":
            self.reading_author = False


def load_quotes(limit=3):
    req = urllib.request.Request(
        QUOTES_URL,
        headers={"User-Agent": "school-vk-bot/1.0"}
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        html_text = response.read().decode("utf-8")

    parser = QuoteParser()
    parser.feed(html_text)
    return parser.quotes[:limit]


def ensure_tasks_file():
    if TASKS_FILE.exists():
        return
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["topic", "tasks"])
    sheet.append(["python", "Напиши функцию, которая считает буквы в строке."])
    sheet.append(["vk", "Добавь кнопку Помощь в клавиатуру бота."])
    sheet.append(["logic", "Добавь проверку пустого сообщения перед обработкой."])
    workbook.save(TASKS_FILE)


def get_random_tasks():
    workbook = load_workbook(TASKS_FILE)
    sheet = workbook.active
    rows = list(sheet.iter_rows(min_row=2, values_only=True))
    topic, task = random.choice(rows) # ИСПРАВЛЕНО: choice
    return f"{topic}: {task}"


# кто сейчас в режиме ввода текста заметки
waiting_for_note = set()
# кто сейчас в режиме ввода id для удаления
waiting_for_delete = set()

QUESTIONS = [
    ("Как звали деревянного мальчика, которого выстругал папа Карло?", "буратино"),
    ("Какой овощ тянули Дед, Бабка, Внучка, Жучка, Кошка и Мышка?", "репка"),
    ("Что потеряла Золушка на балу?", "туфелька"),
    ("Какого цвета шапочка у девочки из знаменитой сказки?", "красный"),
    ("Кто в сказке искал смелость, сердце и мозги у правителя Изумрудного города?", "лев, дровосек и пугало"),
]
GAMES = {}

ANSWERS = {
    "profile": "Профиль появится позже. Сейчас вы тестировщик бота.",
    "tasks": "Задание: добавьте еще одну кнопку.",
    "help": "Нажимайте кнопки, пишите 'старт', 'вакансии python' или 'курсы'.",
}


def init_db():
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, user_id INTEGER, text TEXT)"
        )


def add_note(user_id, text):
    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            "INSERT INTO notes (user_id, text) VALUES (?, ?)", (user_id, text)
        )


def list_notes(user_id):
    with sqlite3.connect(DB_PATH) as connection:
        rows = connection.execute(
            "SELECT id, text FROM notes WHERE user_id = ? ORDER BY id DESC LIMIT 5",
            (user_id,),
        ).fetchall()
    if not rows:
        return [], "Заметок пока нет."
    lines = [f"{i + 1}. (id {row[0]}) {row[1]}" for i, row in enumerate(rows)]
    return rows, "Последние заметки:\n" + "\n".join(lines)


def delete_note(user_id, note_id):
    with sqlite3.connect(DB_PATH) as connection:
        cursor = connection.execute(
            "DELETE FROM notes WHERE id = ? AND user_id = ?", (note_id, user_id)
        )
        return cursor.rowcount > 0


def send_message(vk, peer_id, text, keyboard=None, attachment=None):
    # Убран дублирующий вызов send
    params = {
        "peer_id": peer_id,
        "message": text[:3500],
        "random_id": random.randint(1, 2_147_483_647),
    }
    if keyboard is not None:
        params["keyboard"] = keyboard
    if attachment:
        params["attachment"] = attachment
    vk.messages.send(**params)


def make_keyboard():
    keyboard = VkKeyboard(one_time=False, inline=False)

    keyboard.add_button("Добавить заметку", color=VkKeyboardColor.PRIMARY, payload={"cmd": "add_note"})
    keyboard.add_button("Мои заметки", color=VkKeyboardColor.SECONDARY, payload={"cmd": "list_notes"})
    keyboard.add_button("Удалить заметку", color=VkKeyboardColor.NEGATIVE, payload={"cmd": "delete_note"})
    keyboard.add_line()

    keyboard.add_button("Курсы", color=VkKeyboardColor.POSITIVE, payload={"cmd": "rates"})
    keyboard.add_button("Вакансии", color=VkKeyboardColor.POSITIVE, payload={"cmd": "find_jobs"})
    keyboard.add_button("Старт игры", color=VkKeyboardColor.PRIMARY, payload={"cmd": "start"})
    keyboard.add_line()

    keyboard.add_button("Профиль", color=VkKeyboardColor.SECONDARY, payload={"cmd": "profile"})
    keyboard.add_button("Задания", color=VkKeyboardColor.SECONDARY, payload={"cmd": "tasks"})
    keyboard.add_button("Помощь", color=VkKeyboardColor.NEGATIVE, payload={"cmd": "help"})
    keyboard.add_button("Фото", color=VkKeyboardColor.SECONDARY, payload={"cmd": "photo"})
    keyboard.add_button("Видео", color=VkKeyboardColor.SECONDARY, payload={"cmd": "video"})

    return keyboard.get_keyboard()


def get_command(message):
    payload = message.get("payload")
    if payload:
        try:
            return json.loads(payload).get("cmd", "")
        except (ValueError, TypeError):
            pass
    return message.get("text", "").strip().lower()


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
    for job in jobs:
        location = job.get("jobGeo") or "местоположение не указано"
        level = job.get("jobLevel") or "уровень не указан"
        lines.append(
            f"{job['jobTitle']} - {job['companyName']}\n"
            f"{location}\n{level}\n{job['url']}\nИсточник: Jobicy"
        )
    answer = "\n\n".join(lines)
    JOBS_CACHE[cache_key] = answer
    return answer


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


def start_game(user_id):
    GAMES[user_id] = {"step": 0, "score": 0}
    return QUESTIONS[0][0]


def answer_quiz(user_id, text):
    game = GAMES.get(user_id)
    if game is None:
        return "Напиши: старт"

    question, right_answer = QUESTIONS[game["step"]]
    if text.strip().lower() == right_answer.lower():
        game["score"] += 1

    game["step"] += 1
    if game["step"] >= len(QUESTIONS):
        score = game["score"]
        del GAMES[user_id]
        return f"Игра окончена. Счёт: {score}/{len(QUESTIONS)}"

    return QUESTIONS[game["step"]][0]


def main():
    init_db()
    if not TOKEN or not GROUP_ID:
        raise RuntimeError("Заполните VK_GROUP_TOKEN и VK_GROUP_ID в .env")

    ensure_tasks_file()
    vk_session = vk_api.VkApi(token=TOKEN)
    vk = vk_session.get_api()
    longpoll = VkBotLongPoll(vk_session, GROUP_ID)
    keyboard = make_keyboard()

    print("Бот запущен и слушает сообщения...")

    for event in longpoll.listen():
        # Отсеиваем всё, что не является новым сообщением
        if event.type != VkBotEventType.MESSAGE_NEW:
            continue

        message = event.object.message
        peer_id = message["peer_id"]
        from_id = message["from_id"]
        text = message.get("text", "").strip()
        command = get_command(message)

        # --- Блок "Цитаты" ---
        if text.lower() == "цитаты":
            try:
                quotes = load_quotes()
                answer = "\n\n".join(quotes) or "На странице не найдены цитаты."
            except Exception as error:
                answer = f"Не получилось прочитать сайт: {error}"
            send_message(vk, peer_id, answer, keyboard=keyboard)
            continue

        # --- Блок "Подписка и Рассылка" ---
        if text.lower() == "подписаться":
            SUBSCRIBERS.add(peer_id)
            send_message(vk, peer_id, "Вы подписались на учебную рассылку.", keyboard=keyboard)
            continue
        elif text.lower().startswith("рассылка") and from_id in ADMIN_IDS:
            announcement = text[9:].strip()
            if not announcement:
                send_message(vk, peer_id, "Ошибка: Вы не написали текст для рассылки.", keyboard=keyboard)
            else:
                for subscriber_peer_id in SUBSCRIBERS:
                    send_message(vk, subscriber_peer_id, "Новость: " + announcement)
                send_message(vk, peer_id, f"Отправлено: {len(SUBSCRIBERS)}", keyboard=keyboard)
            continue

        # 1) режим ввода текста заметки
        if from_id in waiting_for_note:
            waiting_for_note.discard(from_id)
            if text:
                add_note(from_id, text)
                send_message(vk, peer_id, "Заметка сохранена.", keyboard=keyboard)
            else:
                send_message(vk, peer_id, "Пустую заметку не сохраняю.", keyboard=keyboard)
            continue

        # 2) режим ввода id для удаления
        if from_id in waiting_for_delete:
            waiting_for_delete.discard(from_id)
            if text.isdigit() and delete_note(from_id, int(text)):
                send_message(vk, peer_id, "Заметка удалена.", keyboard=keyboard)
            else:
                send_message(vk, peer_id, "Не нашёл такую заметку.", keyboard=keyboard)
            continue

        # 3) квиз: все сообщения игрока летят в игру
        if from_id in GAMES and command not in ("start",):
            answer = answer_quiz(from_id, text)
            send_message(vk, peer_id, answer, keyboard=keyboard)
            continue

        # 4) команды по payload или тексту
        if command == "add_note" or text.lower() == "добавить заметку":
            waiting_for_note.add(from_id)
            send_message(vk, peer_id, "Пришли текст заметки одним сообщением.", keyboard=keyboard)

        elif command == "list_notes" or text.lower() == "мои заметки":
            _, answer = list_notes(from_id)
            send_message(vk, peer_id, answer, keyboard=keyboard)

        elif command == "delete_note" or text.lower() == "удалить заметку":
            rows, answer = list_notes(from_id)
            if not rows:
                send_message(vk, peer_id, "Удалять нечего.", keyboard=keyboard)
            else:
                waiting_for_delete.add(from_id)
                send_message(
                    vk, peer_id,
                    "Пришли id заметки для удаления.\n" + answer,
                    keyboard=keyboard,
                    )

        elif command == "start" or text.lower() == "старт":
            answer = start_game(from_id)
            send_message(vk, peer_id, answer, keyboard=keyboard)

        elif text.lower() == "задание":
            try:
                answer = get_random_tasks()
            except Exception as e:
                answer = f"Ошибка чтения файла задач: {e}"
            send_message(vk, peer_id, answer, keyboard=keyboard)

        elif text.lower().startswith("вакансии "):
            try:
                answer = find_jobs(text[9:])
            except urllib.error.HTTPError as error:
                answer = f"API вакансий вернул HTTP {error.code}. Попробуй ещё раз позже."
            except urllib.error.URLError:
                answer = "Не получилось подключиться к API вакансий. Проверь интернет."
            send_message(vk, peer_id, answer, keyboard=keyboard)

        elif command == "find_jobs":
            send_message(vk, peer_id, "Напиши: вакансии <слово>", keyboard=keyboard)

        elif command in ("rates", "usd", "eur", "cny", "gbp", "jpy", "kzt"):
            try:
                rates = load_rates()
                if command == "rates":
                    answer = "\n".join(
                        rates.get(code, "")
                        for code in ("USD", "EUR", "CNY", "GBP", "JPY", "KZT")
                    )
                else:
                    answer = rates.get(command.upper(), "Валюта не найдена")
            except Exception as error:
                answer = f"Не могу получить данные с сайта ЦБ. {error}"
            send_message(vk, peer_id, answer, keyboard=keyboard)

        elif command == "photo" or text.lower() == "фото":
            if PHOTO_ATTACHMENT:
                send_message(vk, peer_id, "Вот фото.", keyboard=keyboard, attachment=PHOTO_ATTACHMENT)
            else:
                send_message(vk, peer_id, "Добавь VK_PHOTO_ATTACHMENT=photoOWNER_ID_MEDIA_ID в .env", keyboard=keyboard)

        elif command == "video" or text.lower() == "видео":
            if VIDEO_ATTACHMENT:
                send_message(vk, peer_id, "Вот видео.", keyboard=keyboard, attachment=VIDEO_ATTACHMENT)
            else:
                send_message(vk, peer_id, "Добавь VK_VIDEO_ATTACHMENT=videoOWNER_ID_MEDIA_ID в .env", keyboard=keyboard)

        else:
            answer = ANSWERS.get(
                command,
                "Неизвестная команда. Нажми кнопку или напиши 'старт'.",
            )
            send_message(vk, peer_id, answer, keyboard=keyboard)


if __name__ == "__main__":
    main()
