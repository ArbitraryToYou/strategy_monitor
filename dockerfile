FROM docker.1ms.run/library/python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai \
    MPLBACKEND=Agg

# 顺带把 Debian apt 源也换成阿里云 ECS 内网源，避免 apt-get 慢
RUN find /etc/apt -type f \( -name 'sources.list' -o -name '*.sources' -o -name '*.list' \) \
      -exec sed -i \
        -e 's|https\?://deb.debian.org/debian|http://mirrors.cloud.aliyuncs.com/debian|g' \
        -e 's|https\?://security.debian.org/debian-security|http://mirrors.cloud.aliyuncs.com/debian-security|g' {} + \
 && apt-get update \
 && apt-get install -y --no-install-recommends tzdata fonts-noto-cjk fontconfig \
 && printf '%s\n' \
      '<fontconfig>' \
      '  <alias><family>Microsoft YaHei</family><prefer><family>Noto Sans CJK SC</family></prefer></alias>' \
      '  <alias><family>SimHei</family><prefer><family>Noto Sans CJK SC</family></prefer></alias>' \
      '</fontconfig>' > /etc/fonts/conf.d/99-cjk-alias.conf \
 && fc-cache -f \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .

# 容器内配置阿里云 ECS 内网 PyPI 源，并放宽超时/重试
RUN pip config set global.index-url http://mirrors.cloud.aliyuncs.com/pypi/simple/ \
 && pip config set global.trusted-host mirrors.cloud.aliyuncs.com \
 && pip install --no-cache-dir --timeout 120 --retries 5 -r requirements.txt

COPY . .

CMD ["python", "monitor.py"]
