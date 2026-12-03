# Legion: предварительная подготовка Linux и условия допуска

COORD-05, проверено 3 декабря 2026. Это инструкция для оператора, не выполненная установка. До принятого настоящего local E2E не запускать внешний туннель и не публиковать платформу. Покупки сервера/домена не нужны и не выполняются.

## Фактический preflight

На текущем Windows-хосте подтверждены i7-12700H / 20 logical CPU, 15.7 GiB RAM, Windows 11 Home build 26200, около 140.5 GiB свободно на C (ниже исходной оценки 150 GB). RTX 3060 задана координатором, GPU-драйвер/CUDA здесь не проверялись и для удалённого GigaChat/Analyst не нужны.

WSL 3.0.5.0, kernel 6.18.58.1-1; единственная перечисленная distro — docker-desktop, WSL2, Stopped. Отдельная Ubuntu не установлена. Docker CLI 29.9.3 и Compose 5.7.0 доступны, но Linux daemon не отвечает (dockerDesktopLinuxEngine pipe отсутствует). Это не пройденный Docker smoke. Версия/работоспособность приложения Docker Desktop отдельно не подтверждены. cloudflared и tailscale в PATH не найдены.

HypervisorPresent=true, а WMI VirtualizationFirmwareEnabled=false: этот набор признаков не доказывает выключенную VT при активном гипервизоре. Не менять BIOS по одному WMI-флагу; проверить фактический старт Linux VM/WSL и Engine. Никаких служб, `.wslconfig`, BIOS, firewall, power plan или сетей этой задачей не менялось.

## Вариант и ресурсы

| Режим | Назначение | Начальные пределы |
|---|---|---|
| WSL2 + Docker Desktop, отдельная Ubuntu/демо-учётная запись | Предварительная сборка и доверенные platform/unit tests | Общий WSL memory=6GB, processors=6, swap=0; ориентир 50 GB диска |
| Отдельная изолированная Linux VM | Предпочтительная внешняя граница для B03 и недоверенного candidate на личном ноутбуке | Ubuntu 24.04 LTS x86_64, 5 GiB RAM / 5 vCPU / до 50 GB virtual disk; при отдельном egress gateway максимум ещё 512 MiB/1 vCPU, общий потолок 6 GiB/6 vCPU |

Не запускать одновременно две тяжёлые среды с независимыми лимитами 6 GB. Оставить Windows около 10 GB RAM и CPU для личной работы. Ориентировочный диск 50 GB: OS 8, образы/cache 25, данные/checkouts 8, артефакты/logs 4, reserve 5. Для двух VM делить этот же бюджет, а не выделять 50 каждой. WSL VHD сам по себе не даёт такого жёсткого лимита: измерять фактическое место, не считать sparse-file limit физически зарезервированной ёмкостью.

Windows Home поддерживает Linux containers через WSL2; роль Hyper-V на Home недоступна. Для отдельной VM возможен проверенный текущий VirtualBox из официального источника с Ubuntu; совместимость с уже активным Windows hypervisor и производительность нужно проверить на Legion до выбора. Не отключать защиту Windows/Hyper-V ради скорости. Гипервизор пока не установлен/не протестирован. [Docker Windows requirements](https://docs.docker.com/desktop/setup/install/windows-install/), [Microsoft Hyper-V editions](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/get-started/Install-Hyper-V).

## WSL preflight: доверенный локальный этап

1. Оператор сохраняет существующие WSL настройки и останавливает свои Linux задачи. В PowerShell: `wsl --version`, `wsl --list --verbose`, `wsl --list --online`. При необходимости обновить WSL официальным `wsl --update`. Выбрать Ubuntu-24.04 из доступного списка, установить `wsl --install -d Ubuntu-24.04`, создать отдельного Linux demo user. Не использовать системную docker-desktop distro как рабочую Ubuntu.
2. В существующий `%UserProfile%\.wslconfig` вручную добавить/согласовать параметры, не перезаписывая весь чужой файл:

```ini
[wsl2]
memory=6GB
processors=6
swap=0
localhostForwarding=true
```

3. В новой demo Ubuntu `/etc/wsl.conf` отключить удобные каналы к Windows; ниже шаблон, не обещание изоляции:

```ini
[automount]
enabled=false
mountFsTab=false
[interop]
enabled=false
appendWindowsPath=false
[boot]
systemd=true
```

4. Только после сохранения личной работы выполнить `wsl --shutdown`, затем запустить нужную distro явно. Эта команда останавливает ВСЕ WSL окружения, включая Docker backend. Проверить `free -h`, `nproc`, `findmnt` и отсутствие `/mnt/c`/других Windows mounts и Windows executables в PATH. Держать checkout на Linux filesystem, не под `/mnt/c`.
5. В Docker Desktop выбрать Linux containers / WSL2 backend и интеграцию только с demo distro; не включать API over TCP. После запуска приложение должно дать успешный `docker version` с секцией Server, `docker info`, `docker compose version`. Проверить daemon context, BuildKit и cgroup limits. Пока этого нет — readiness FAIL.

`.wslconfig` глобален для WSL2, `wsl.conf` относится к distro; параметры меняются после остановки VM. Отключение automount/interop лишь уменьшает случайный доступ: привилегированный Linux процесс может восстановить каналы. Поэтому WSL + личный Docker Desktop не принимается как единственная доказанная граница враждебного кода. [Microsoft WSL configuration](https://learn.microsoft.com/en-us/windows/wsl/wsl-config), [Docker WSL backend](https://docs.docker.com/desktop/features/wsl/).

## Отдельная VM: границы для B03

Создать demo VM с указанными пределами. Установить Docker Engine + Compose plugin из подписанного официального apt repository по [Docker Ubuntu guide](https://docs.docker.com/engine/install/ubuntu/); выбрать проверенные версии и записать их, не заменять pinned project images на latest. Требования repo: Engine 28+ / BuildKit / Compose 2.30+; Python 3.11 и Node 22 берутся из lockfiles/контейнеров, uv 0.13.11 для host worker. Ubuntu 24.04 не требует смены системного Python: 3.11 ставится отдельно для проекта.

Не включать shared folders, shared clipboard/drag-drop, USB, GPU/3D passthrough, Windows credentials passing или личные home/SSH/OneDrive/VPN каталоги. Не добавлять bridged adapter в домашнюю LAN. Вне candidate держать platform repo, evaluator/expected outputs, secrets и Docker control socket. Пример разделения внутри VM: `/srv/mts/platform`, `/srv/mts/workspaces/<run_id>`, `/srv/mts/eval/<run_id>`; только конкретный candidate subtree виден своему execution-контейнеру, никакого mount всего `/srv/mts` или `/`.

NAT сам по себе разрешает исходящий трафик к host/LAN. Host-only также даёт доступ к host; это не автоматическая изоляция. До запуска candidate B должен подтвердить блокировку guest→Windows/home-LAN/metadata и лишних IPv4/IPv6 путей. Для более строгой границы: только internal virtual network к отдельно управляемому egress gateway, без прямого NAT/bridge в рабочей VM; gateway разрешает trusted controller только DNS/NTP/HTTPS к проверенным provider endpoints/registry во время bootstrap. Административные правила находятся вне sandbox и не доступны candidate; после bootstrap лишний egress закрывается. Не наследовать личный VPN/маршруты Windows. Конкретную политику B проверяет ограниченными probes, не сканированием домашней сети. Если независимый egress boundary не обеспечен — untrusted E2E и remote access остаются закрыты.

B03 sandbox: non-root, read-only rootfs, no network/caps, no-new-privileges, PID/CPU/memory/time/output limits, только candidate mount и tmpfs. Docker daemon доступен доверенному controller, не LLM tools/API/UI/candidate. Предложение первых per-run limits для измерения B: 2 GiB / 2 vCPU / 128 PIDs, 120s на команду, RunContext до 1200s и 30 calls. Это не готовая конфигурация main; B подтверждает нагрузкой. Один active sandbox, сборки выполнять до запуска задач, по одному образу; не повышать потолок VM при OOM без решения координатора.

[Oracle networking modes](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/networkingdetails.html), [host/guest integration features](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/guestadditions.html). Ограничения VM/контейнера снижают риск, не гарантируют отсутствие escape. Docker published ports могут обходить ufw: одного `ufw deny` недостаточно, нужны loopback bindings и проверенные Docker/egress правила. [Docker firewall behavior](https://docs.docker.com/engine/network/packet-filtering-firewalls/).

## Локальная платформа и очередь

После готовности Engine клонировать public repo внутрь Linux demo storage без личного Git credential store. Использовать фиксированный принятый commit; команды генерации двух DB passwords и Compose — [infrastructure/README.md](../infrastructure/README.md). GigaChat credential/CA только у trusted worker в защищённых файлах/окружении; не сохранять в repo, image, logs, browser или candidate. Не читать и не переносить Windows credential stores/VPN configs.

Прямые проверки оператора:

```sh
docker version
docker compose version
cd /srv/mts/platform/infrastructure
docker compose config --quiet
docker compose build backend
docker compose build frontend
docker compose up -d --wait --wait-timeout 180
docker compose ps -a
curl -fsS http://127.0.0.1:5173/health
curl -fsS http://127.0.0.1:5173/api/v1/projects
```

Не требовать ready ads-analytics до материализации/регистрации B03. Не включать B02_FIXTURE_MODE для настоящего demo. Рабочий B03 start command ещё должен предоставить B: нынешний B02 worker только fake/failed. Запуск существующего Compose не подтверждает Sandbox.

Для Windows browser при VM использовать доверенный admin SSH port-forward к guest loopback Frontend, а не менять Compose на 0.0.0.0. Пример после настройки оператором ограниченного loopback SSH входа VM: `ssh -N -L 127.0.0.1:5173:127.0.0.1:5173 -p 2222 demo@127.0.0.1`. Это только административный канал, его credentials не видны агенту; host-side port 2222 нельзя публиковать в LAN/Internet. WSL localhost forwarding также проверить, не полагаться на него без теста.

Платформенный PostgreSQL не имеет published port. `worker-host.yml` допускает только guest loopback 55432 для trusted worker, не туннелируется наружу. Никогда не публиковать Docker API 2375/2376, Docker socket или DB 5432/55432. Remote proxy направляется только в Frontend, который проксирует API.

Рабочий предел: один active, максимум один queued, остальные заявки отвергаются явным сообщением (B должен согласовать/реализовать admission cap перед remote gate). Singleton claim B02 не ограничивает длину очереди. До этого — только операторская localhost-сессия, без общедоступного create-task. Проверить cancel, stale lease, рост volumes/logs; stop admission при свободном demo budget <5 GB или устойчивом дефиците RAM. Никакого автоматического `prune --volumes`; очищать лишь известные завершённые candidate/artifacts после сохранения evidence.

## HTTPS и авторизация: только после принятого local E2E

Без покупки домена предпочтителен закрытый доступ Tailscale Serve: отдельная demo identity, HTTPS включён, явные ACL/grants только разрешённым пользователям/устройствам. Tailscale Serve делится сервисом внутри tailnet; это не публичный URL для любого браузера. Оператор/зрители должны иметь согласованный tailnet доступ. Не включать Funnel, subnet routing или exit-node; не переносить личную VPN конфигурацию. Проверить текущие тарифные/организационные условия без оплаты, не считать SaaS план бессрочно гарантированным.

Коннектор и его node state размещаются в доверенной proxy/admin boundary вне candidate и изолированной execution VM, не монтируются в sandbox. После gate оператор сверяет `tailscale serve --help`, включает только proxy порта 5173 (например `tailscale serve 5173`), проверяет HTTPS и deny для чужого пользователя. Не экспортировать директории/домашнюю папку. Закрытие Serve и отзыв demo node должны восстанавливать недоступность. Прямой origin остаётся loopback. [Tailscale Serve: HTTPS/access controls](https://tailscale.com/docs/features/tailscale-serve).

Если уже есть действующий домен на Cloudflare и нужен доступ обычным браузером: named Tunnel + Access self-hosted application, allowlist конкретных identities, короткая сессия/MFA где доступна, default deny; connector только к loopback Frontend. Access создаётся до публикации hostname. Проверить защиту UI И /api, анонимный/чужой запрос, обход origin и закрытие туннеля. Domain prerequisite означает: если домена нет, этот вариант не использовать, ничего не покупать. Quick Tunnel с случайным публичным URL без auth запрещён. [Cloudflare prerequisites / policies](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/).

TLS туннеля не является авторизацией. Встроенный B02 API пока не предоставляет публичную multi-user auth; внешний identity gate обязателен для remote. Заголовкам identity доверять только от выбранного proxy; origin нельзя открывать в обход. Пока E2E/auth/admission/security tests не приняты, никакой URL не создаётся.

## Сон и восстановление

На время подтверждённого demo — питание от сети, открытая крышка/вентиляция и наблюдение за RAM/температурой. Оператор сохраняет текущий `powercfg /query`, затем при необходимости вручную применяет только AC-timeouts: `powercfg /change standby-timeout-ac 0`, `powercfg /change hibernate-timeout-ac 0`; после demo возвращает прежние значения. Battery sleep и Windows lock/PIN не отключать. [Microsoft powercfg](https://learn.microsoft.com/en-gb/windows-hardware/design/device-experiences/powercfg-command-line-options).

После перезапуска: запустить выбранную VM/WSL и Docker, восстановить только platform services через Compose и проверить migrations/health. Затем B03 recovery проверяет stale leases и отмены, только один worker; незавершённый run не переисполняется автоматически и не становится ready. B должен дать supervisor/service unit с корректным working directory, Python 3.11/locks, secret permissions, зависимости Docker/DB и журналом без секретов. Автозапуск worker/туннеля до security gate не настраивать; внешний доступ включать вручную после health/admission checks. На Windows Docker Desktop обычно требует пользовательскую сессию: не обещать unattended boot, пока это не протестировано.

Предрепетиционный тест: перезапуск, чистый health, дважды старт worker (второй отвергается), истёкший lease, cancel под нагрузкой, один полный local E2E, запрет Windows/LAN/key-store/VPN/socket access, отказ неавторизованному клиенту, отключение интернет-канала и честный резерв. Результаты фиксировать, не путать подготовленную инструкцию с пройденной проверкой.
