# ใช้ Base Image ที่มีอยู่แล้วในเครื่อง (Alpine Linux) เพื่อแก้ปัญหา TLS Handshake Timeout
FROM taskmanagementpb-main-backend:latest

# ตั้งค่า Working Directory ใน Container
WORKDIR /app

# เปลี่ยน apk repository เป็น http เพื่อเลี่ยงปัญหา TLS/SSL Inspection บล็อก และติดตั้ง Python
RUN sed -i 's/https/http/g' /etc/apk/repositories && \
    apk add --no-cache python3 py3-pip

# คัดลอก requirements.txt และติดตั้ง dependencies ผ่าน pip โดยใช้ --trusted-host
COPY requirements.txt .
RUN pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org --trusted-host pypi.python.org --break-system-packages -r requirements.txt

# คัดลอกโค้ดทั้งหมด
COPY . .

# สร้าง Volume สำหรับเก็บข้อมูล
VOLUME ["/app/data"]

# รันระบบ Paper Trading
CMD ["python3", "main_paper_trade.py"]
