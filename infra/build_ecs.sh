#!/bin/bash
# Build and push Docker image for ECS Fargate app
# Ejecutar desde la raíz del proyecto: bash infra/build_ecs.sh

# Moverse a la raíz del proyecto (un nivel arriba de infra/)
cd "$(dirname "$0")/.." || exit 1

# Paso 1: Crear el repositorio ECR
aws ecr create-repository \
    --repository-name future-sales-pred \
    --region us-east-1

ECR_URI=$(aws ecr describe-repositories \
    --repository-names future-sales-pred \
    --region us-east-1 \
    --query "repositories[0].repositoryUri" \
    --output text)

echo "ECR URI: $ECR_URI"

# Paso 2: Construir la imagen Docker
# Autenticarse en ECR
aws ecr get-login-password --region us-east-1 | \
    docker login --username AWS --password-stdin \
    "$(aws sts get-caller-identity --query Account --output text).dkr.ecr.us-east-1.amazonaws.com"

# Build y push (en SageMaker se requiere --network sagemaker)
docker build --network sagemaker -t "${ECR_URI}:latest" .
docker push "${ECR_URI}:latest"

#Paso 3: Desplegar la aplicación con CloudFormation
VPC_ID=$(aws ec2 describe-vpcs \
    --filters "Name=isDefault,Values=true" \
    --query "Vpcs[0].VpcId" \
    --output text --region us-east-1)

SUBNET_IDS=$(aws ec2 describe-subnets \
    --filters "Name=vpc-id,Values=${VPC_ID}" "Name=defaultForAz,Values=true" \
    --query "Subnets[*].SubnetId" \
    --output text --region us-east-1 | tr '\t' ',')

aws cloudformation deploy \
    --template-file infra/ecs-fargate-app.yaml \
    --stack-name future-sales-pred-app \
    --capabilities CAPABILITY_NAMED_IAM \
    --parameter-overrides \
        VpcId="${VPC_ID}" \
        SubnetIds="${SUBNET_IDS}" \
        ImageUri="${ECR_URI}:latest" \
        ServiceName="future-sales-pred" \
    --region us-east-1


# obtener url y mostrarla

APP_URL=$(aws cloudformation describe-stacks \
    --stack-name future-sales-pred-app \
    --query "Stacks[0].Outputs[?OutputKey=='AppURL'].OutputValue" \
    --output text --region us-east-1)

echo "App URL: $APP_URL"
