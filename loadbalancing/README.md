# Балансування навантаження: 3 екземпляри відгуків за nginx

Застосунок з [`serverless/`](../serverless/README.md) (Лаба №8) запаковано в контейнер і запущено трьома екземплярами. Перед ними стоїть nginx як єдина точка входу, дані всі екземпляри тримають у спільній таблиці DynamoDB у LocalStack. Усе піднімається одним `docker compose up`.

## Архітектура

```mermaid
flowchart LR
    client["Клієнт<br/>(curl, traffic.py)"]
    subgraph compose["docker compose: mini-eshop-lb"]
        nginx["nginx :8090<br/>upstream reviews_app<br/>round robin"]
        app1["app1 :8091<br/>server.py + handler.py"]
        app2["app2 :8092"]
        app3["app3 :8093"]
        ls[("LocalStack<br/>DynamoDB: Reviews")]
        init["init-table<br/>(одноразовий)"]
    end
    client -->|"єдина точка входу"| nginx
    nginx --> app1
    nginx --> app2
    nginx --> app3
    app1 --> ls
    app2 --> ls
    app3 --> ls
    init -.->|"створює таблицю"| ls
    client -.->|"напряму, без балансування"| app2
```

- **`app/server.py`** — невеликий HTTP-сервер на стандартній бібліотеці Python. Він перетворює HTTP-запит на подію у форматі API Gateway і викликає **незмінений** `lambda_handler` з `serverless/src/handler.py`. Отже, логіка відгуків та сама, що в Лабі №8, змінився лише спосіб запуску.
- **Ідентифікатор екземпляра.** Кожна відповідь має заголовок `X-Instance-Id` (`app1`, `app2`, `app3`, береться зі змінної `INSTANCE_ID`). `GET /whoami` повертає ідентифікатор, hostname контейнера і час роботи.
- **`GET /health`** перевіряє доступність таблиці: `200 {"status":"healthy"}` або `503 {"status":"unhealthy"}`. Його використовує healthcheck Docker.
- **Без стану.** Екземпляри нічого не зберігають у себе, тому взаємозамінні: відгук, створений через `app2`, читається з `app1` чи `app3`.
- **`init-table`** — одноразовий контейнер, який створює таблицю `Reviews` і завершується. Екземпляри стартують лише після його успішного завершення (`service_completed_successfully`).

## nginx

`nginx/nginx.conf`, головне:

```nginx
upstream reviews_app {
    zone reviews_app 64k;
    server app1:8000 resolve max_fails=1 fail_timeout=10s;
    server app2:8000 resolve max_fails=1 fail_timeout=10s;
    server app3:8000 resolve max_fails=1 fail_timeout=10s;
}
...
proxy_connect_timeout 1s;
proxy_next_upstream error timeout http_502 http_503 http_504;
proxy_next_upstream_tries 3;
add_header X-Upstream $upstream_addr always;
```

- **Round robin** (за замовчуванням): запити йдуть по колу app1 → app2 → app3.
- **Пасивна перевірка здоров'я:** якщо запит до екземпляра закінчився помилкою (`max_fails=1`), nginx 10 с (`fail_timeout`) не шле на нього запити, а потім пробує знову.
- **Повтор на інший екземпляр** (`proxy_next_upstream`): помилка з'єднання, таймаут або 502/503/504 не доходять до клієнта, nginx пробує наступний екземпляр.
- **`resolve` + `resolver 127.0.0.11 valid=5s`:** nginx кожні 5 с заново питає вбудований DNS Docker, де живуть `app1–3`. Зупинений контейнер зникає з DNS і з розподілу. Якщо після рестарту контейнер отримає нову IP-адресу, nginx її підхопить.
- **Журнал** `log_format balancer` пише, на який екземпляр пішов запит (`upstream=`) і з яким статусом. Повтор видно як дві адреси через кому.
- Відкритий nginx не робить активних перевірок здоров'я (це є лише в nginx Plus), а healthcheck Docker на балансування не впливає. Тому відмову екземпляра nginx помічає за помилкою реального запиту або за зникненням імені з DNS.

## Запуск

```bash
cd loadbalancing
docker compose up -d --build       # LocalStack, таблиця, app1–3, nginx (~15 с)
docker compose ps                  # app1–3 healthy, init-table Exited (0)
curl -i localhost:8090/whoami      # X-Instance-Id змінюється з кожним запитом
```

Порти:
- **8090** — nginx (з балансуванням);
- **8091–8093** — app1–app3 напряму (без балансування);
- **4567** — LocalStack (DynamoDB, CloudWatch, SNS, SQS) для AWS CLI.

Зупинити все: `docker compose down`. Після зміни `nginx/nginx.conf` при запущеному стеку виконайте `docker compose exec nginx nginx -s reload`: файл примонтовано, і `docker compose up` контейнер nginx не перезапускає.

## Експерименти

`traffic.py` шле серію GET-запитів (`-n` штук або `--duration` секунд, `-c` паралельних клієнтів) і рахує, який екземпляр відповів, коди відповідей, помилки й затримки. `--timeline` друкує розподіл за кожну секунду.

```bash
python traffic.py -n 300 -c 4                                    # розподіл через nginx
python traffic.py --url http://localhost:8092/reviews -n 300     # напряму на app2
bash failover.sh                                                 # 40 с трафіку; app2 зупиняється на 10-й с, стартує на 25-й
bash failover.sh http://localhost:8092/reviews                   # те саме без балансувальника
docker compose logs nginx | grep ", "                            # запити, які nginx повторив на інший екземпляр
```

Результати (2026-12-02, Docker Desktop на Windows):

| Експеримент | Через nginx | Напряму на app2 |
|---|---|---|
| 300 запитів, 4 клієнти | 100 / 100 / 100 | усі на app2 |
| app2 зупинено на 15 с (40 с трафіку, 4 клієнти) | **0 помилок** з 8926; 2 запити nginx повторив на інший екземпляр | **434 помилки** з 4965; ~18 с без жодної відповіді |
| повернення app2 після `start` | у розподілі через ~4–5 с | одразу, як процес готовий |
| 16 клієнтів, кожен екземпляр обмежено до 0,2 CPU, `/reviews` | **174** запити/с, p50 35 мс | 62 запити/с, p50 220 мс |

Без обмеження CPU пропускна здатність `/reviews` однакова в обох випадках (~330 запитів/с, генератор у мережі Docker). Вузьке місце там — спільний LocalStack (146% CPU, тоді як екземпляри по ~30%), а не екземпляри застосунку.

## Юніт-тести

```bash
python -m unittest discover -s tests -v     # 16 тестів, без Docker і LocalStack
```

Тести перевіряють перетворення HTTP-запиту на подію, `X-Instance-Id` у кожній відповіді, `/whoami`, `/health` (200 і 503) і CRUD через `lambda_handler` з фейковою таблицею. Ще 7 тестів стосуються метрик CloudWatch і `/chaos` (див. нижче).

## Метрики CloudWatch і Alarm

Екземпляри також публікують свої метрики (запити, помилки, час обробки) у CloudWatch у тому ж LocalStack, а два Alarm стежать за часткою помилок і затримкою. Для перевірки Alarm є `/chaos`, яким вмикаються штучні збої. Опис, скрипти, сценарій навантаження й графіки — у [`cloudwatch/README.md`](cloudwatch/README.md).

## Знахідки й обмеження

- **Черга з'єднань.** У `ThreadingHTTPServer` черга нових з'єднань за замовчуванням лише 5. При 16 паралельних клієнтах напряму на один екземпляр ядро відкидало зайві з'єднання, клієнт повторював через 1–3 с, і було ~11 запитів/с із затримкою ~2 с. Через nginx на кожен екземпляр припадало ~5 з'єднань, тож проблеми не було. Виправлено: `request_queue_size = 128`.
- **Межа генератора на Windows.** При сотнях нових з'єднань за секунду в Windows закінчуються локальні порти (TIME_WAIT), і `traffic.py` отримує `OSError`. Для вимірів під високим навантаженням генератор запускається в мережі compose:
  `docker compose run --rm --no-deps -v "$(pwd -W)/traffic.py:/app/traffic.py:ro" app1 python traffic.py --url http://nginx/reviews -c 16 --duration 10`
- **Обмеження CPU для експерименту:** `docker update --cpus 0.2 mini-eshop-lb-app1-1 mini-eshop-lb-app2-1 mini-eshop-lb-app3-1`. Зняти: `docker compose up -d --force-recreate --no-deps app1 app2 app3` (`--cpus 0` ліміт не знімає).
- **LocalStack у стеку один**, і він не зберігає дані між перезапусками. Відмова LocalStack зупиняє всі екземпляри (`/health` → 503): балансування не захищає від відмови спільної бази.
- Якщо nginx запускається, коли якийсь екземпляр зупинений, завдяки `resolve` він все одно стартує (ділить запити між рештою) і підхоплює екземпляр за кілька секунд після його старту (виміряно ~9 с). Без `resolve` nginx з невідомим іменем в `upstream` не запустився б зовсім.
