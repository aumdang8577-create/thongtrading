FROM taskmanagementpb-main-backend:latest
WORKDIR /app
RUN sed -i 's/https/http/g' /etc/apk/repositories && \
    apk add --no-cache python3 py3-pip
COPY requirements.txt .
RUN pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org --trusted-host pypi.python.org --break-system-packages -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["python3", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
