# A01 — проверка GigaChat API

Публичный тариф Sber для физлиц указывает Freemium: 365 млн токенов
генерации текстов на 12 месяцев (250 млн Lite, 40 млн Pro, 25 млн Max,
50 млн Ultra), один поток. Сверьте доступность и лимиты в своём проекте.
Публичный тариф подтверждает наличие API, а разрешение на использование
в данном хакатоне требует правил организатора. В репозитории есть только
условное разрешение. Используйте синтетические данные.

Источники: [тариф](https://developers.sber.ru/docs/ru/gigachat/tariffs/individuals),
[квоты](https://developers.sber.ru/docs/ru/gigachat/limitations),
[быстрый старт](https://developers.sber.ru/docs/ru/gigachat/individuals-quickstart),
[функции](https://developers.sber.ru/docs/ru/gigachat/guides/functions/overview).

## Воспроизведение

Из корня checkout:

```powershell
python -m unittest discover -s tests -v
python -m unittest discover -s agent_core/tests -v
python -m pip install -r agent_core/spikes/requirements-a01.lock
```

Зависимости smoke устанавливайте в отдельном виртуальном окружении.
В личном кабинете Sber создайте проект GigaChat API для физлица и получите
ключ авторизации по официальному быстрому старту. В PowerShell 7 введите его
в окружение текущего процесса скрытым вводом. Установите сертификаты по
инструкции Sber и передайте путь к доверенному PEM-файлу. После подтверждения
правил хакатона и Freemium начните с получения списка моделей. Затем укажите
точный ID модели из списка, для которой подтверждена бесплатная квота.

```powershell
$env:GIGACHAT_CREDENTIALS = Read-Host -MaskInput 'Ключ авторизации GigaChat'
python -m agent_core.spikes.gigachat_smoke --confirm-freemium --ca-bundle 'C:\certs\trusted-ca.pem'
python -m agent_core.spikes.gigachat_smoke --confirm-freemium --ca-bundle 'C:\certs\trusted-ca.pem' --model 'ID_ИЗ_СПИСКА'
Remove-Item Env:GIGACHAT_CREDENTIALS
```

Первый запуск делает OAuth и запрос моделей. Второй повторяет эти проверки
и добавляет три последовательных запроса генерации: текст с Python внутри
JSON, вызов функции и финальный ответ после передачи результата. Разбор
сгенерированного Python выполняется через AST, который проверяет синтаксис.
В отчёт попадают модельные ID, результаты проверок и задержки в секундах.
Обычные тесты используют подставные ответы. Перегрузка провайдера преднамеренно
не создаётся. Проверка редактирования файла и прогона сгенерированных тестов
отложена до появления безопасной изолированной среды.

## Предложение для ADR-002

Начать с [официального SDK](https://github.com/ai-forever/gigachat) и
ограниченного последовательного цикла, если живой smoke пройдёт. Эта схема
позволяет валидировать вызов до исполнения, хранить историю и ограничивать
число обращений. [LangChain GigaChat](https://github.com/ai-forever/langchain-gigachat)
даёт адаптер сообщений и функций, а [LangGraph](https://github.com/langchain-ai/langgraph)
добавляет сохранение и возобновление графа. Для одного линейного цикла
практическое преимущество этих дополнительных зависимостей пока не выявлено.
ADR-002 остаётся на решении координатора. Производственная точка входа
`run_agent(context, tools, emit, gate)` относится к A02. Инструмент spike
локальный, чистый и не относится к утверждённым инструментам ToolPort.
