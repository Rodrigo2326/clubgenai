#############################################################################
# Plantilla de variables
#
#   cp ejemplo.tfvars terraform.tfvars
#
# terraform.tfvars esta ignorado por git: no subas tu correo ni tu IP.
#############################################################################

# OBLIGATORIO. Recibe los avisos de presupuesto. Sin un correo valido no hay
# forma de enterarse de que el entorno lleva dias encendido.
correo_alertas = "tu.correo@ejemplo.com"

# Restringe quien alcanza el balanceador. Averigua tu IP con:
#   curl https://checkip.amazonaws.com
# Dejalo vacio ("") si vas a sustentar desde otra red.
mi_ip_cidr = ""

#############################################################################
# Tamano del entorno
#
# Los valores por defecto dejan una sesion de 4 horas en 0,79 USD con IGV.
#############################################################################

# agentes_deseados = 2     # nodos trabajadores. Con 1 se ahorra 0,04 USD/hora
#                          # pero Spark y la prueba de carga compiten por CPU
# tipo_instancia_agente = "t3.medium"
# tipo_instancia_servidor = "t3.medium"

#############################################################################
# Presupuesto
#############################################################################

# umbral_presupuesto_bajo = 15
# umbral_presupuesto_alto = 30
