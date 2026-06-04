FROM python:3.12-slim
 
WORKDIR /app
 
# Install dependencies
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
 
# Copy app
COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY .env.example .env.example
 
# Set port — NOT default (PS Portal requirement)
ENV PORT=5100
ENV PROXY_PREFIX=/proxy/5100
 
EXPOSE 5100
 
CMD ["python", "backend/app.py"]
 