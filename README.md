# SYSOP1 DNS Portal

The SYSOP1 DNS Portal automates local DNS registration for Apache name-based virtual hosting exercises. Students submit a domain name and their web server IP address. The portal checks the naming convention, IAM and assigned IP address before registering the exact DNS entry in Pi-hole. Teachers manage DNS records directly through the Pi-hole web interface.

## Installation

Requires Ubuntu Server with Pi-hole v6 on the same machine and internet access for Python dependencies.

Clone the GitHub repository (replace `YOUR-USERNAME/sysop1-dns` with the actual repository owner and name):

```bash
sudo apt install -y git
sudo git clone https://github.com/nelcae96/SYSOP1_DNS_PORTAL.git /opt/sysop1-dns
cd /opt/sysop1-dns
sudo bash install.sh
```

Alternatively, install or update using the packaged ZIP:

```bash
sudo unzip -o sysop1-dns-portal.zip -d /opt
cd /opt/sysop1-dns
sudo bash install.sh
```

When prompted for `Pi-hole web interface password:`, enter the password you normally use to log into Pi-hole (with two-factor authentication disabled). The portal needs it to register DNS entries. Input is hidden. If the password is incorrect, the installer asks again. Press Ctrl+C to cancel.

## Update

For an installation cloned from GitHub:

```bash
cd /opt/sysop1-dns
sudo git pull --ff-only
sudo bash install.sh
```

For an installation from ZIP, use the ZIP installation commands above with the new release. Updates retain the student list and reuse the saved password if it is still valid.

## Student assignments

```bash
sudo nano /opt/sysop1-dns/students.csv
```

```csv
iam,ip_address
abcde123,192.168.10.21
fghij456,192.168.10.22
```

Use the actual IAM and IP assignments. The file is created by the installer. No restart is required after editing. Never commit student assignments or Pi-hole credentials to GitHub.

## Usage

Open `http://<server-ip>:8080/`.

Example: `www.steam-abcde123.lu` → `192.168.10.21`.

Manage registered entries in the Pi-hole GUI under Local DNS Records.

## Student messages

| Situation | Message |
|---|---|
| Successful registration | DNS entry successfully registered. You can now use your domain name to access your web server, provided Apache is configured correctly. |
| Incorrect domain naming convention | Invalid domain name. Your domain name must follow the pattern domainname-`<iam>`.extension (e.g. www.luxembourg-bruli123.lu). Replace `<iam>` with your own IAM. |
| Unknown IAM | Invalid IAM. Make sure you have entered your own IAM correctly in the domain name. |
| Invalid IP address | Invalid IPv4 address. Please enter the IPv4 address of your Apache web server. |
| Incorrect IP assignment | The IP address does not match your assigned web server. Please verify your web server's IP address. |
| Domain already registered | This domain name is already registered. |
| Domain registered with a different IP | This domain name is already registered with a different IP address. Please contact your teacher. |
| Missing input | Please enter a domain name and an IP address. |
| Too many requests | Too many requests. Please wait a moment before trying again. |
| Registration failure | DNS registration failed. Please contact your teacher. |
| Invalid request | Invalid request. |

Both fields retain their values after an error and are cleared after successful registration.

## Clear all local DNS records

```bash
# Stop the student portal
sudo systemctl stop sysop1-dns

# Display existing local DNS records
sudo pihole-FTL --config dns.hosts
```

**Warning:** The next command deletes all configured local host records, including manually added entries. Back up Pi-hole first. CNAME records are not deleted.

```bash
# Delete all local DNS host records
sudo pihole-FTL --config dns.hosts '[]'

# Restart the student portal
sudo systemctl start sysop1-dns
```

## Uninstall

Back up the student list if needed, then uninstall:

```bash
sudo cp /opt/sysop1-dns/students.csv ~/students-backup.csv
sudo bash /opt/sysop1-dns/uninstall.sh
```

Removes the portal, service, student list and API credentials. Pi-hole and DNS records are retained.
