FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates tzdata && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir numpy==2.5.5 opencv-python-headless==5.1.0.95
RUN curl --fail --location --retry 3 https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/object_detection_yolox/object_detection_yolox_2022nov.onnx -o /opt/yolox.onnx && echo "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063  /opt/yolox.onnx" | sha256sum -c -
WORKDIR /app
COPY app ./app
USER 10001:10001
CMD ["python", "-m", "app.analyze"]
