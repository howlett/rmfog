# hwr, built from its own folder:  docker build services/hwr
FROM python:3.12-slim
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir --require-hashes --no-deps -r /requirements.txt
COPY hwr.py /hwr.py
EXPOSE 8100
USER nobody
CMD ["python3", "/hwr.py"]
