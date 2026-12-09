# SYSOP1 DNS Portal

The SYSOP1 DNS Portal automates local DNS registration for Apache name-based virtual hosting exercises.

Students submit a domain name and the IPv4 address of their web server. The portal validates the domain naming convention, IAM and assigned IP address before automatically registering the DNS entry in Pi-hole.

Teachers manage registered DNS entries directly through the Pi-hole web interface.

## Requirements

- Ubuntu Server
- Pi-hole v6 installed on the same server
- Internet access for installation

## Installation

```bash
cd ~
sudo apt install -y git
sudo git clone https://github.com/nelcae96/SYSOP1_DNS_PORTAL.git /opt/sysop1-dns
cd /opt/sysop1-dns
sudo bash install.sh
```

When prompted for the Pi-hole web interface password, enter the password you normally use to log into Pi-hole (with two-factor authentication disabled).

Password input is hidden. If the password is incorrect, the installer asks again. Press `Ctrl+C` to cancel.

## Student Assignments

Edit the student assignment file:

```bash
sudo nano /opt/sysop1-dns/students.csv
```

Example:

```csv
iam,ip_address
abcde123,192.168.10.21
fghij456,192.168.10.22
```

Replace the example values with the actual student IAMs and assigned web server IP addresses.

The file is automatically created during installation. No service restart is required after editing.

Never upload student assignments or Pi-hole credentials to GitHub.

## Usage

Access the student portal at:

`http://<server-ip>:8080/`

Students enter their domain name and the IPv4 address of their web server.

Example:

- Domain name: `www.steam-abcde123.lu`
- IP address: `192.168.10.21`

Multiple subdomains and different domain extensions are allowed. Each DNS entry must be submitted individually.

Registered DNS entries can be viewed, edited and deleted through the Pi-hole web interface under **Local DNS Records**.

## Student Messages

| Situation | Message |
|---|---|
| Successful registration | DNS entry successfully registered. You can now use your domain name to access your web server, provided Apache is configured correctly. |
| Incorrect domain naming convention | Invalid domain name. Your domain name must follow the pattern domainname-`<iam>`.extension (e.g. www.luxembourg-bruli123.lu). Replace `<iam>` with your own IAM. |
| Unknown IAM | Invalid IAM. Make sure you have entered your own IAM correctly in the domain name. |
| Invalid IP address | Invalid IPv4 address. Please enter the IPv4 address of your Apache web server. |
| Incorrect IP assignment | The IP address does not match your assigned web server. Please verify your web server's IP address. |
| Domain already registered | This domain name is already registered. |
| Domain registered with a different IP address | This domain name is already registered with a different IP address. Please contact your teacher. |
| Missing input | Please enter a domain name and an IP address. |
| Too many requests | Too many requests. Please wait a moment before trying again. |
| Registration failure | DNS registration failed. Please contact your teacher. |
| Invalid request | Invalid request. |

Input fields retain their values after an unsuccessful submission and are cleared after successful registration.

## Clear All Local DNS Records

Stop the portal and display the existing local DNS records:

```bash
sudo systemctl stop sysop1-dns
sudo pihole-FTL --config dns.hosts
```

**Warning:** The following command deletes all configured local DNS host records, including manually added entries. Back up Pi-hole before proceeding. CNAME records are not affected.

```bash
sudo pihole-FTL --config dns.hosts '[]'
```

Start the portal again:

```bash
sudo systemctl start sysop1-dns
```

Student assignments remain unchanged.

## Update

```bash
cd /opt/sysop1-dns
sudo git pull --ff-only
sudo bash install.sh
```

Updates preserve student assignments, existing DNS records and the stored Pi-hole password if it is still valid.

## Uninstall

Back up the student assignment file if needed:

```bash
sudo cp /opt/sysop1-dns/students.csv ~/students-backup.csv
```

Uninstall the portal:

```bash
cd ~
sudo bash /opt/sysop1-dns/uninstall.sh
```

The uninstaller removes the portal, systemd service, student assignments and stored Pi-hole credentials.

Pi-hole and existing DNS records remain unaffected.
