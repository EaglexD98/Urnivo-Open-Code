# Publicar gratuitamente en Streamlit Community Cloud

La entrada es `public_app.py`: sirve los resultados públicos en `/` y la
administración en `/admin`. La página pública muestra resultados y progreso, sin
tablas de recolectores, revisión individual de JRV ni fotografías. `/admin` exige
iniciar sesión antes de leer o mostrar información operativa. `app.py` también
exige autenticación si se ejecuta directamente.

## Primera publicación: simulación sin secretos

1. Subir este proyecto a un repositorio de GitHub, preferentemente privado si se
   incorporarán catálogos de personas reales. El repositorio privado y el acceso
   público al dashboard son configuraciones independientes.
2. Entrar en <https://share.streamlit.io/> y conectar GitHub.
3. Crear una aplicación seleccionando repositorio, rama y **`public_app.py`** como
   archivo de entrada. Usar Python **3.11** en Advanced settings.
4. No configurar token para esta primera prueba: la configuración predeterminada
   usa los datos ficticios incluidos y muestra el aviso de simulación.
5. Configurar el acceso a la aplicación como público y compartir su enlace
   `https://<nombre>.streamlit.app`.

No es necesario comprar dominio ni contratar servidor. El servicio gratuito tiene
límites de recursos y puede suspender la aplicación cuando no recibe visitas;
no garantiza disponibilidad continua ni capacidad ilimitada.

## Activar la administración

En Streamlit Community Cloud, abrir Settings → Secrets y añadir **al final** del
contenido existente (sin borrar claves de Kobo):

```toml
[admin]
username = "TU_USUARIO_ADMINISTRADOR"
password = "TU_CONTRASENA_ADMINISTRADOR"
```

Guardar y entrar en `https://<nombre>.streamlit.app/admin`. Esta sección también
puede guardarse localmente en `.streamlit/secrets.toml`, excluido de Git.
Las variables `URNIVO_ADMIN_USERNAME` y `URNIVO_ADMIN_PASSWORD`, cuando ambas
están configuradas, tienen prioridad sobre Secrets.

Sin credenciales configuradas, `/admin` permanece cerrado y la página pública
sigue funcionando. No hay una contraseña predeterminada dentro del código.
Usar una contraseña fuerte antes de incorporar actas reales.

El acceso dura como máximo una hora por sesión. Cerrar sesión elimina también
los datos retenidos y las selecciones de esa sesión. Cambiar las credenciales
revoca el acceso previo en la siguiente ejecución. Tras cinco intentos fallidos,
esa sesión espera un minuto; este límite no sustituye una contraseña fuerte ni
un proveedor de identidad si se amplía el uso del sistema.

## Conectar Kobo

En Advanced settings → Secrets, configurar (sin subir estos valores a GitHub):

```toml
ELECTION_CONFIG = "config/election.production.yaml"
KOBO_API_TOKEN = "PEGAR_EL_TOKEN_REAL_AQUI"
```

Estas claves deben ir **antes** de `[admin]`, ya que son claves raíz de TOML.

Las claves raíz de Secrets se exponen como variables de entorno. El proyecto ya
lee `ELECTION_CONFIG` y también admite el token mediante `st.secrets`.
La entrada pública vuelve a consultar Kobo cada `dashboard.refresh_seconds`
mientras la página está abierta.

Antes de usar datos reales, sustituir los catálogos ficticios y realizar el ensayo
completo de recepción y validación. Los cambios de configuración y de los cuatro
catálogos invalidan su caché y los resultados procesados al volver a ejecutar la
aplicación. En Kobo, el temporizador provoca esa ejecución automáticamente; en CSV
sin actualización automática, recargar la página. El `.gitignore` no convierte datos reales en públicos
seguros: no reemplazar los CSV ficticios por datos personales en un repositorio
público. No subir fotos ni exportaciones privadas.

## Archivos excluidos de Git

Se excluyen tokens locales y sus copias, archivos `.env`, Secrets reales de
Streamlit, claves privadas, entornos Python y las carpetas `data/private/`,
`data/exports/`, `data/attachments/` y `backups/`. El archivo
`.streamlit/secrets.example.toml` contiene solo instrucciones y puede subirse.

Comprobar antes de preparar el primer commit:

```bash
git check-ignore -v apikey.txt .env .streamlit/secrets.toml
git status --short --untracked-files=all
git add --dry-run .
```

Gitignore no protege secretos que ya estén versionados ni detecta credenciales
pegadas dentro del código. Revisar siempre el contenido del commit.

## Verificación local

```bash
streamlit run public_app.py
```

Documentación oficial:

- <https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy>
- <https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management>
- <https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app>
