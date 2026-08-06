FROM node:20-alpine

WORKDIR /workspace
COPY frontend/package.json frontend/package.json
WORKDIR /workspace/frontend
RUN npm install
WORKDIR /workspace
COPY frontend frontend
COPY features features

WORKDIR /workspace/frontend
CMD ["npm", "run", "dev"]
