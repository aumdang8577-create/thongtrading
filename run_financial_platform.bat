@echo off
echo Starting Financial Market Analytics & Social Listening Platform...
docker-compose -f docker-compose-financial.yml up --build -d
echo Platform launched!
echo - Frontend: http://localhost:3000
echo - Backend API: http://localhost:8000
