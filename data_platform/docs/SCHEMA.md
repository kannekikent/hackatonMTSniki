# Схема advertising 1.0

`schemas/advertising.json` — собственный небольшой реляционный формат `c01-relational-v1`, а не JSON Schema и не DDL. Валидатор `validation.py` реализует перечисленные ниже правила. Машинная схема задаёт закрытый набор таблиц/полей, тип, nullable, enum, minimum/maximum, format, primary_key, foreign_keys и unique. FK ссылается на PK указанной таблицы. Изменение диалекта/бизнес-правил требует новой версии. JSON-документ содержит ровно `schema_version`, `seed`, `observed_until`, `tables`; все таблицы — массивы объектов. Пустые таблицы разрешены (в частности, ноль кликов — корректный исход), но маленький опубликованный fixture содержит все шесть сущностей.

Все ID — канонические UUID-строки нижнего регистра. Все временные поля — UTC-строки `YYYY-MM-DDTHH:MM:SS.sssZ`, календарно корректные, не позже `observed_until`. Денежные значения — целое число микро-RUB (1 RUB = 1 000 000), диапазон [0, 10^12], без float. Boolean не является integer. Все поля обязательны; только `publisher_category` допускает JSON null. Неизвестные поля/таблицы запрещены. Не хранить имя, email, IP, cookie, настоящий advertising ID или геолокацию.

## Поля

| Таблица / назначение | Поле | Тип и ограничения | Смысл |
|---|---|---|---|
| users: синтетический профиль | user_id | UUID, PK | ID без привязки к человеку |
| | created_at | UTC | Профиль создан до первого RTB-запроса |
| | interest | enum games, shopping, travel | Неизменяемый синтетический интерес |
| campaigns: настройки | campaign_id | UUID, PK | Кампания |
| | category | enum games, shopping, travel | Неизменяемая категория |
| | starts_at / ends_at | UTC, start < end | Активность в полуинтервале [start,end) |
| | budget_micros | integer, микро-RUB | Общий бюджет кампании |
| rtb_requests: аукцион | request_id | UUID, PK | Одна рекламная возможность |
| | user_id | UUID, FK users | Владелец профиля |
| | requested_at | UTC | До показа |
| | device | enum mobile, desktop | Устройство в запросе |
| | placement | enum feed, banner | Тип размещения |
| | floor_price_micros | integer, микро-RUB | Нижняя цена за показ |
| | auction_status | enum won, lost | Результат аукциона, не CTR-признак |
| impressions: доставка и снимок контекста | impression_id | UUID, PK | Единица CTR-наблюдения |
| | request_id | UUID, FK rtb_requests, unique | Максимум один показ на запрос |
| | user_id | UUID, FK users | Совпадает с пользователем запроса |
| | campaign_id | UUID, FK campaigns | Кампания активна на shown_at |
| | shown_at | UTC | Момент прогнозирования CTR |
| | device / placement | те же enum | Снимки из RTB-запроса |
| | interest_snapshot | enum games, shopping, travel | Интерес на момент показа |
| | category_snapshot | enum games, shopping, travel | Категория на момент показа |
| | publisher_category | enum news, sports, entertainment или null | Контекст издателя; null = неизвестно при показе |
| | billed_cost_micros | integer, микро-RUB | Финальная стоимость, исключена из CTR |
| clicks: первое нажатие | click_id | UUID, PK | Дедуплицированный клик |
| | impression_id | UUID, FK impressions, unique | Не более одного целевого клика |
| | clicked_at | UTC | shown_at < click <= shown_at + 24h |
| events: последующая телеметрия | event_id | UUID, PK | Событие |
| | impression_id | UUID, FK impressions | Причинный показ |
| | event_type | enum view, conversion | Максимум одно событие каждого типа на показ |
| | occurred_at | UTC | [shown_at, shown_at + 7d], conversion строго после клика |

## Связи и правила

```mermaid
erDiagram
  users ||--o{ rtb_requests : requests
  users ||--o{ impressions : sees
  campaigns ||--o{ impressions : delivers
  rtb_requests ||--o| impressions : wins
  impressions ||--o| clicks : first_click
  impressions ||--o{ events : emits
```

У запроса won ровно один показ, у lost показов нет. RTB включён по задаче C01; это упрощённый аукцион без bidstream/биржи. Задержка requested_at → shown_at составляет [0,1] секунду. Контекст пользователя, устройства и размещения согласован; campaign/user атрибуты в v1 неизменяемы, поэтому snapshot совпадает со справочниками. При появлении изменяемых профилей в C02 нужен point-in-time join по valid_from/valid_to, а не последний профиль.

Стоимость каждого показа не ниже floor; суммарные затраты кампании не превышают budget. Пейсинг, конкурентные ставки и бюджетные списания во времени не моделируются в C01. Событие conversion возможно только при наличии соответствующего клика. `view` — синтетическая телеметрия просмотра после доставки, не дополнительный показ. Клик не дублируется в events; CTR считается из impressions + clicks, без размножения строк при join с events. Raw ETL в дальнейшем может содержать дубли/плохие записи; канонические таблицы — только после нормализации, ошибочные сценарии создаются отдельно.

Каждый показ для обучения имеет полностью наблюдённое 24-часовое окно: shown_at + 24h <= observed_until. `clicked_24h` выводится отдельно как 1 при наличии клика, иначе 0. Клики позже окна не входят в этот CTR (если такие события добавятся в будущем, хранить отдельно). Ни отсутствие незрелого клика, ни поздняя конверсия не используются как отрицательная метка или признак. Временная граница клика включительна; конец split/campaign исключителен.

`validation.py` проверяет типы/ключи/ссылки/кардинальности/бюджеты/времена и зрелость метки. Он не является защитой от враждебных файлов: неизвестный candidate JSON/CSV должен разбираться с ограничением размера/глубины в изолированном evaluator, описанном в benchmark.
