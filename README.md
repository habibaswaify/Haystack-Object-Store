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

to add images

```bash
curl.exe -X POST http://localhost:8080/photos -H "Content-Type: image/png" --data-binary  "@photo_path"
```

to fetch images

```bash
curl.exe http://localhost:8080/photos/<id> -o full.webp
curl.exe "http://localhost:8080/photos/<id>?size=thumb" -o thumb.webp
```

to delete images

```bash
curl.exe -X DELETE http://localhost:8080/photos/<id>
```