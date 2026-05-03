import json
from datetime import datetime, timedelta
import requests
from openai import OpenAI
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.live import Live
from rich.spinner import Spinner
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.markdown import Markdown
from rich.theme import Theme
from rich.box import ROUNDED


custom_theme = Theme({
    "info": "cyan",
    "warning": "yellow",
    "error": "bold red",
    "success": "bold green",
    "temp": "bright_cyan",
    "weather": "bright_blue",
    "date": "bright_magenta",
    "city": "bold bright_yellow",
})

console = Console(theme=custom_theme)

LM_STUDIO_URL = "http://127.0.0.1:1234/v1"
MODEL_NAME = "qwen/qwen3-4b-2507"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

llm_client = OpenAI(base_url=LM_STUDIO_URL, api_key="not-needed")
last_city = None


def geocode_city(city: str) -> dict | None:
    params = {"name": city, "count": 1, "language": "ru", "format": "json"}
    try:
        with console.status(f"[info]🔍 Ищем город [city]{city}[/city]...[/info]", spinner="dots"):
            resp = requests.get(GEOCODING_URL, params=params, timeout=5)
            resp.raise_for_status()
            data = resp.json()
            if "results" in data and data["results"]:
                r = data["results"][0]
                return {"lat": r["latitude"], "lon": r["longitude"], "name": r.get("name", city)}
    except Exception as e:
        console.print(f"[error]✗ Ошибка геокодинга: {e}[/error]")
    return None


def fetch_weather(lat: float, lon: float, forecast_days: int = 8) -> dict | None:
    params = {
        "latitude": lat, "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
        "timezone": "auto",
        "forecast_days": forecast_days
    }
    try:
        with console.status("[info]🌐 Загружаем прогноз погоды...[/info]", spinner="moon"):
            resp = requests.get(FORECAST_URL, params=params, timeout=10)
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        console.print(f"[error]✗ Ошибка Open-Meteo: {e}[/error]")
    return None


def weather_code_info(code: int) -> tuple[str, bool, bool]:
    mapping = {
        0: ("☀️ ясно", False, False), 1: ("🌤️ преимущественно ясно", False, False),
        2: ("⛅ переменная облачность", False, False), 3: ("☁️ пасмурно", False, False),
        45: ("🌫️ туман", False, False), 48: ("❄️ иней/изморозь", False, False),
        51: ("🌦️ лёгкая морось", True, False), 53: ("🌧️ умеренная морось", True, False),
        55: ("🌧️ сильная морось", True, False), 56: ("🌨️ лёгкая ледяная морось", True, False),
        57: ("🌨️ сильная ледяная морось", True, False),
        61: ("🌧️ небольшой дождь", True, False), 63: ("🌧️ умеренный дождь", True, False),
        65: ("⛈️ сильный дождь", True, False),
        66: ("🌨️ лёгкий ледяной дождь", True, False), 67: ("🌨️ сильный ледяной дождь", True, False),
        71: ("🌨️ небольшой снег", False, True),
        73: ("🌨️ умеренный снег", False, True), 75: ("❄️ сильный снег", False, True),
        77: ("🌨️ снежные зёрна", False, True),
        80: ("🌧️ небольшой ливень", True, False), 81: ("🌧️ умеренный ливень", True, False),
        82: ("⛈️ сильный ливень", True, False),
        85: ("🌨️ небольшой снегопад", False, True), 86: ("❄️ сильный снегопад", False, True),
        95: ("⚡ гроза", True, False),
        96: ("⚡ гроза с градом", True, False), 99: ("⚡ гроза с крупным градом", True, False)
    }
    return mapping.get(code, ("❓ неизвестно", False, False))


def format_current_weather(data: dict, city_name: str) -> Panel:
    cur = data["current"]
    temp = cur["temperature_2m"]
    feels = cur["apparent_temperature"]
    hum = cur["relative_humidity_2m"]
    wind = cur["wind_speed_10m"]
    code = cur["weather_code"]
    desc, _, _ = weather_code_info(code)
    time_str = cur["time"]

    temp_color = "bright_red" if temp > 20 else "bright_cyan" if temp > 0 else "blue"

    content = Text()
    content.append(f"📍 {city_name} • {time_str}\n\n", style="bold")
    content.append("🌡️  Температура:  ", style="info")
    content.append(f"{temp}°C", style=f"bold {temp_color}")
    content.append(f" (ощущается как {feels}°C)\n", style="dim")
    content.append(f"🌤️  Погода:       [weather]{desc}[/weather]\n")
    content.append(f"💨 Ветер:        {wind} м/с\n")
    content.append(f"💧 Влажность:    {hum}%")

    return Panel(content, title="[bold bright_yellow]🌤️ Текущая погода[/bold bright_yellow]",
                 border_style="bright_blue", padding=(1, 2), box=ROUNDED)


def format_daily_weather(data: dict, city_name: str, day_offset: int) -> Panel | None:
    daily = data["daily"]
    if day_offset >= len(daily["time"]):
        return None

    date = daily["time"][day_offset]
    tmin = daily["temperature_2m_min"][day_offset]
    tmax = daily["temperature_2m_max"][day_offset]
    code = daily["weather_code"][day_offset]
    desc, rain, snow = weather_code_info(code)
    precip = daily["precipitation_sum"][day_offset]
    wind = daily["wind_speed_10m_max"][day_offset]

    if precip > 0:
        if rain and snow:
            precip_type = "🌨️ дождь со снегом"
        elif rain:
            precip_type = "🌧️ дождь"
        elif snow:
            precip_type = "❄️ снег"
        else:
            precip_type = f"💧 осадки ({precip} мм)"
    else:
        precip_type = "☀️ без осадков"

    content = Text()
    content.append(f"📅 {date} • {city_name}\n\n", style="bold date")
    content.append("🌡️  Диапазон:  ", style="info")
    content.append(f"{tmin}°C", style="blue")
    content.append(" … ", style="dim")
    content.append(f"{tmax}°C", style="bright_red")
    content.append("\n")
    content.append(f"🌤️  Погода:    [weather]{desc}[/weather]\n")
    content.append(f"💧 Осадки:    {precip_type}\n")
    content.append(f"💨 Ветер:     до {wind} м/с")

    title = "📅 Завтра" if day_offset == 1 else f"📅 Прогноз на {day_offset} день" if day_offset > 1 else "📅 Сегодня"
    return Panel(content, title=f"[bold]{title}[/bold]",
                 border_style="bright_magenta", padding=(1, 2), box=ROUNDED)


def format_week_summary(data: dict, city_name: str) -> Panel:
    daily = data["daily"]
    table = Table(show_header=False, box=ROUNDED, border_style="bright_blue", padding=(0, 1))
    table.add_column("Дата", style="date", width=12)
    table.add_column("Температура", style="temp", width=14)
    table.add_column("Погода", style="weather", width=25)
    table.add_column("Осадки", width=15)

    labels = ["Сегодня", "Завтра", "Послезавтра"]

    for i in range(min(7, len(daily["time"]))):
        date = daily["time"][i]
        tmin = daily["temperature_2m_min"][i]
        tmax = daily["temperature_2m_max"][i]
        code = daily["weather_code"][i]
        desc, _, _ = weather_code_info(code)
        precip = daily["precipitation_sum"][i]
        precip_str = f"{precip} мм" if precip > 0 else "—"

        day_label = labels[i] if i < len(labels) else date.split("-")[2]
        temp_range = f"[blue]{tmin}°[/blue]…[bright_red]{tmax}°[/bright_red]"

        table.add_row(f"{day_label}\n[dim]{date}[/dim]", temp_range, desc, precip_str)

    return Panel(table, title=f"[bold bright_yellow]📊 Прогноз на неделю: {city_name}[/bold bright_yellow]",
                 border_style="bright_blue", padding=(1, 2))


def extract_city_and_time(user_message: str) -> dict:
    system_prompt = (
        "Ты — инструмент извлечения параметров погодного запроса. "
        "Из сообщения пользователя извлеки город, смещение дня (0 - сегодня, 1 - завтра, 2 - послезавтра, "
        "3 - через 3 дня, и т.д.) и флаг недельного прогноза (true, если запрос охватывает несколько дней, "
        "например 'на неделю', 'на 5 дней'). "
        "Верни строго JSON: {\"city\": \"название\"|null, \"day_offset\": число|null, \"week_summary\": bool}. "
        "Никаких комментариев."
    )
    try:
        with console.status("[info]🤔 Анализирую запрос...[/info]", spinner="bouncingBall"):
            resp = llm_client.chat.completions.create(
                model=MODEL_NAME,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message}
                ],
                temperature=0.0,
                max_tokens=80,
            )
        raw = resp.choices[0].message.content.strip()
        if not raw and hasattr(resp.choices[0].message, "reasoning_content"):
            raw = resp.choices[0].message.reasoning_content.strip()
        if raw.startswith("```"):
            parts = raw.split("```")
            if len(parts) >= 2:
                raw = parts[1]
                if raw.startswith("json"):
                    raw = raw[4:]
        data = json.loads(raw)
        city = data.get("city") if isinstance(data, dict) else None
        if city and isinstance(city, str) and city.lower() in ("", "none", "null"):
            city = None
        day_offset = data.get("day_offset") if isinstance(data, dict) else None
        if day_offset is not None and not isinstance(day_offset, int):
            try:
                day_offset = int(day_offset)
            except:
                day_offset = None
        week_summary = data.get("week_summary", False) if isinstance(data, dict) else False
        return {"city": city, "day_offset": day_offset, "week_summary": bool(week_summary)}
    except Exception as e:
        console.print(f"[dim][DEBUG] LLM extraction error: {e}[/dim]")
        return {"city": None, "day_offset": None, "week_summary": False}


def get_city_and_time(user_message: str) -> tuple[str | None, int | None, bool]:
    global last_city
    info = extract_city_and_time(user_message)
    city = info["city"]
    if city:
        last_city = city
    else:
        city = last_city
    day_offset = info["day_offset"]
    week_summary = info["week_summary"]
    if day_offset is None and not week_summary:
        day_offset = 0
    return city, day_offset, week_summary


def ask_weather_assistant(user_message: str, weather_context: str | None) -> str:
    system_prompt = (
        "Ты — полезный ассистент по погоде. На основе предоставленных данных "
        "о погоде дай совет по одежде, активности или просто ответь на вопрос. "
        "Если данных нет, честно скажи об этом и предложи уточнить город. "
        "Отвечай кратко, дружелюбно и по-русски. "
        "Не используй внутренние размышления, сразу давай готовый ответ."
    )
    messages = [{"role": "system", "content": system_prompt}]
    if weather_context:
        messages.append({"role": "user", "content": f"{user_message}\n\nДанные о погоде:\n{weather_context}"})
    else:
        messages.append({"role": "user", "content": user_message})

    try:
        with console.status("[info]💬 Формирую ответ...[/info]", spinner="dots2"):
            resp = llm_client.chat.completions.create(
                model=MODEL_NAME,
                messages=messages,
                temperature=0.7,
                max_tokens=512
            )
        content = resp.choices[0].message.content
        if not content and hasattr(resp.choices[0].message, "reasoning_content"):
            reasoning = resp.choices[0].message.reasoning_content
            if reasoning:
                marker = "Drafting the content:"
                if marker in reasoning:
                    content = reasoning.split(marker, 1)[1].strip()
                else:
                    lines = [l.strip() for l in reasoning.split("\n") if l.strip()]
                    if lines:
                        final = []
                        for line in reversed(lines):
                            if line.startswith(("Option", "Note:", "Thinking")):
                                break
                            final.insert(0, line)
                        content = "\n".join(final)
        return content if content else "Извините, не удалось сформулировать ответ."
    except Exception as e:
        return f"[error]Ошибка при обращении к LLM: {e}[/error]"


def print_header():
    header = Text()
    header.append("🌤️  ПОГОДНЫЙ АССИСТЕНТ  🌤️", style="bold bright_yellow")
    console.print(Panel(header, style="on blue", expand=False))
    console.print("[info]✨ Прогноз на сегодня, завтра, а также на неделю[/info]")
    console.print("[dim]💡 Подсказка: введите 'выход' для завершения[/dim]\n")


def print_connection_status(success: bool, message: str = ""):
    if success:
        console.print("[success]✓ Связь с LM Studio установлена[/success]\n")
    else:
        console.print(Panel(f"[error]✗ {message}[/error]", border_style="red", title="Ошибка подключения"))


def main():
    global last_city
    console.clear()
    print_header()

    try:
        llm_client.chat.completions.create(model=MODEL_NAME, messages=[{"role": "user", "content": "ping"}],
                                           max_tokens=5)
        print_connection_status(True)
    except Exception as e:
        print_connection_status(False, f"Нет связи с LM Studio: {e}")
        return

    while True:
        try:
            user_input = console.input("[bold bright_cyan]❯ [/bold bright_cyan]").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[warning]👋 До свидания![/warning]")
            break

        if user_input.lower() in ("выход", "exit", "quit"):
            console.print("[success]✓ До свидания! Хорошего дня! ☀️[/success]")
            break

        if not user_input:
            continue

        city, day_offset, week_summary = get_city_and_time(user_input)
        weather_text = None

        if not city:
            console.print(Panel("[info]📍 Город не указан.\nПопробуйте: [bold]'Какая погода в Москве?'[/bold][/info]",
                                border_style="yellow", title="Подсказка", expand=False))
        else:
            console.print(f"[info]🏙️  Город:[/info] [bold city]{city}[/bold city]")
            geo = geocode_city(city)
            if not geo:
                console.print("[error]✗ Город не найден в Open-Meteo[/error]")
            else:
                city_name = geo["name"]
                data = fetch_weather(geo["lat"], geo["lon"], forecast_days=8)
                if not data:
                    console.print("[error]✗ Не удалось получить данные о погоде[/error]")
                else:
                    if week_summary:
                        weather_panel = format_week_summary(data, city_name)
                        weather_text = str(weather_panel.renderable)
                    elif day_offset is not None:
                        if day_offset == 0:
                            weather_panel = format_current_weather(data, city_name)
                            weather_text = str(weather_panel.renderable)
                        else:
                            weather_panel = format_daily_weather(data, city_name, day_offset)
                            if weather_panel is None:
                                console.print(
                                    f"[warning]⚠️ Прогноз доступен только на {len(data['daily']['time']) - 1} дней вперёд[/warning]")
                                continue
                            weather_text = str(weather_panel.renderable)
                    else:
                        weather_panel = format_current_weather(data, city_name)
                        weather_text = str(weather_panel.renderable)

                    if weather_panel:
                        console.print(weather_panel)
                        console.print("[success]✓ Данные загружены[/success]\n")

        console.print(Panel("🤖 [bold]Ассистент[/bold]", style="on bright_black", expand=False))
        answer = ask_weather_assistant(user_input, weather_text)

        if "[error]" in answer:
            console.print(f"[error]{answer}[/error]")
        else:
            console.print(Markdown(answer))
        console.print()


if __name__ == "__main__":
    main()