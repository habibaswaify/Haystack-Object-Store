# Haystack Object Store

Start everything:

```bash
docker compose up -d --build --wait
```

Run the tests + metrics graph:

```bash
./failure_tests.sh          
# writes results/check.log, result.json, metrics.csv, graph.png
```

Unit tests 
 ```bash

 cd frontend && pip install -r requirements-dev.txt && pytest -q
 
 ```

