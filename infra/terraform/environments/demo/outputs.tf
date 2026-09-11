output "public_ip" {
  value = aws_eip.demo.public_ip
}

output "ssh_command" {
  value = "ssh -i <tu-llave.pem> ubuntu@${aws_eip.demo.public_ip}"
}

output "app_url" {
  value = "http://${aws_eip.demo.public_ip}:${var.app_port}"
}
