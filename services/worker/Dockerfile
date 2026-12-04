# CPU image by default. For NVIDIA GPUs build with:
#   --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu124
FROM python:3.12-slim AS base
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
ARG MODEL=yolov8n.pt
ARG OPEN_VOCAB_MODEL=yolov8s-worldv2.pt

# HOME holds caches (e.g. the CLIP text encoder) so they can be baked in and
# read by the non-root runtime user.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HOME=/opt/home YOLO_CONFIG_DIR=/opt/home/ultralytics
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 ffmpeg git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN pip install --index-url ${TORCH_INDEX} torch torchvision
COPY requirements.txt .
# ultralytics pulls the GUI build of OpenCV; keep only the headless one.
RUN pip install -r requirements.txt \
    && pip uninstall -y opencv-python && pip install --force-reinstall --no-deps opencv-python-headless==5.1.0.95

# Bake all weights in so pods start without internet access: the standard
# model, the open-vocabulary model and the text encoder it uses for prompts.
RUN mkdir -p /models "$HOME" && cd /models && python -c "\
from ultralytics import YOLO; YOLO('${MODEL}'); \
m = YOLO('${OPEN_VOCAB_MODEL}'); m.set_classes(['person', 'hand'])" \
    && chmod -R a+rwX "$HOME" /models
# Everything is installed now; never pip-install or download at runtime.
ENV VISIONOPS_MODEL_PATH=/models/${MODEL} VISIONOPS_OPEN_VOCAB_MODEL_PATH=/models/${OPEN_VOCAB_MODEL} \
    YOLO_AUTOINSTALL=false YOLO_OFFLINE=true

COPY visionops_worker ./visionops_worker
RUN useradd --uid 10001 --no-create-home app
USER 10001
EXPOSE 9100
ENTRYPOINT ["python", "-m", "visionops_worker"]
