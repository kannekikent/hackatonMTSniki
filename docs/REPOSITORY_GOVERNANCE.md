# Командные права и защита main

Владелец `kannekikent` только координирует и принимает результаты. A — `lit-kostyan`, B — `flidwsws`, C — `duckl1ngg`; все используют Codex. Разработчикам достаточно Write, административные права не требуются. Write всех трёх разработчиков подтверждён через GitHub API. Приглашения для назначенных разработчиков не требуются.

## Проверки PR
`scripts/check_pr_role.py` сверяет фактического автора PR (`github.event.pull_request.user.login`) с ролью префикса: `a/`, `b/`, `c/`, `coord/`. Особая историческая ветка `chore/INIT-01-bootstrap` разрешена только координатору. `scripts/check_scope.py` затем проверяет изменённые пути, включая удаления и переносы. Данные события передаются только через env и кавычки; `pull_request_target` не используется, токены и секреты PR не нужны.

CODEOWNERS отвечает за владельцев и запросы review, а не разграничивает Git-права. Проверки workflow также должны проходить независимое review: автор PR может предложить изменения самого workflow, и префикс/CI не заменяет защиту main и человеческую проверку. Изменения CI, scripts и CODEOWNERS разрешены только координационным PR.

## Окончательное решение и слияние
Только `kannekikent` принимает окончательное решение и объединяет PR с main. `lit-kostyan`, `flidwsws`, `duckl1ngg` сохраняют Write: создают ветки, отправляют коммиты, открывают PR, комментируют и проводят техническое review. Успешный CI и Approve не дают им права merge в main.

Ruleset [Coordinator-only merge](https://github.com/kannekikent/hackatonMTSniki/rules/28418848), ID `28418848`, подтверждён через GitHub API:
- target: `branch`; enforcement: `active`;
- include: только `refs/heads/main`; exclude: пусто;
- правило `update` (Restrict updates);
- единственное исключение: `RepositoryRole`, actor_id `5` (Repository Admin), bypass_mode `pull_request`;
- bypass для Write, Maintain, пользователей, команд или приложений не добавлен.

На момент настройки единственный Admin — `kannekikent`. Если администраторов станет больше, правило разрешит merge и им: перед выдачей Admin пересмотреть политику. Рабочие ветки не попадают под ruleset. Auto-merge выключен на уровне репозитория.

## Классическая защита main
Существующая защита сохранена без изменений и подтверждена повторным GET:
1. Обязательный PR и минимум одно одобрение от другого участника; автор не одобряет собственный PR. Для PR координатора технический Approve даёт другой участник, merge всё равно выполняет координатор.
2. Dismiss stale approvals: включено.
3. Обязательный `contracts-and-scope` от GitHub Actions (app_id `15368`); strict: true.
4. Require conversation resolution: включено.
5. Include administrators / enforce_admins: включено.
6. Allow force pushes и Allow deletions: выключено.
7. Require review from Code Owners: выключено; CODEOWNERS нужен для ответственности и запросов review.

Исключение нового ruleset относится только к его Restrict updates. Оно не отключает классическую защиту: координатор должен выполнить её требования и не получает обычного обхода CI, review или запрета прямого push. Правила применяются совместно согласно [документации GitHub](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets#about-rule-layering). Видимость остаётся публичной.

## Проверка настройки
В Settings → Rules → Rulesets открыть Coordinator-only merge, сверить main, Restrict updates и единственное Admin-исключение в режиме For pull requests only. Через API проверить `GET /repos/kannekikent/hackatonMTSniki/rulesets/28418848`, `/rules/branches/main`, `/branches/main/protection`, `/collaborators` и поле `allow_auto_merge` репозитория. Сверить, что правила не применяются к рабочим веткам и единственный Admin по-прежнему kannekikent.

Настройки проверены через API; фактические попытки merge от аккаунтов разработчиков не выполнялись. Контрольная проверка от их аккаунта: открыть готовый к merge PR в main после CI и независимого Approve и убедиться, что слияние недоступно. Не выдавать временный bypass и не менять защиту ради проверки.

Milestone первого этапа — `Foundation — Days 1–2`, дни 1–2 — 1–2 декабря 2026 года, срок milestone — 2 декабря. Первые Issues A01/B01/C01 назначаются соответствующим разработчикам; свои рабочие ветки они создают сами. Фактические остатки лимитов участники сообщают сами; 70% — только начальная оценка.
