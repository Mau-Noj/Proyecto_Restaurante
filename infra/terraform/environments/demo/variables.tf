variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "project_name" {
  type    = string
  default = "proyecto-restaurante-demo"
}

variable "instance_type" {
  type        = string
  default     = "t3.small"
  description = "t3.micro entra en la capa gratuita pero con 1GB de RAM va apretado corriendo Postgres+Redis+Django a la vez. t3.small (2GB) es mas confiable para mostrarle esto a un cliente."
}

variable "root_volume_size" {
  type    = number
  default = 20
}

variable "key_name" {
  type        = string
  description = "Key Pair de EC2 ya creado en la cuenta de AWS (consola EC2 > Key Pairs, o `aws ec2 create-key-pair`)"
}

variable "allowed_ssh_cidr" {
  type        = string
  description = "Tu IP publica en formato CIDR, ej. 203.0.113.10/32. Nunca 0.0.0.0/0"
}

variable "app_port" {
  type        = number
  default     = 8000
  description = "Puerto donde corre el contenedor de Django (gunicorn/runserver), abierto a internet para poder mostrar la demo"
}
