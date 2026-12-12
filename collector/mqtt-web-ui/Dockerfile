# Image of the service 'mqtt-web-ui': the web page of the heat pumps, and the program that serves it. See README.md
FROM python:3.14.10-slim-trixie

# The 2 libraries of the service and what they need. requirements.txt fixes the version and the hash of each file
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore --require-hashes --no-deps -r /tmp/requirements.txt \
 && rm /tmp/requirements.txt

# The service runs as the user 'garden'. It owns 1 folder, /data, where the Docker volume of the service is mounted
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin garden \
 && mkdir /data \
 && chown garden:garden /data

WORKDIR /app
COPY service/ service/
COPY page/ page/
# Makes page/built/, the 3 files of the page that the service serves
RUN python page/build.py

USER garden
EXPOSE 8090
CMD ["python", "-u", "-m", "service"]
