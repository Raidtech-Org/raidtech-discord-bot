# Raidtech Discord Bot

Bot Discord modulaire qui regroupe plusieurs services Raidtech dans **un seul processus Discord**.

## Modules

- **Uptime Kuma** : publie et actualise un tableau de bord de statut dans un salon Discord, avec mise à jour de la présence du bot.
- **Raidtech Roadmap** : surveille l'API de la roadmap et publie les releases ayant le statut `Released`. Une base SQLite évite les notifications en double et permet de signaler les mises à jour. Une capture de la page de release peut être jointe à la notification.

Les modules utilisent une session HTTP partagée et sont chargés comme extensions `discord.py`.

## Prérequis

- Docker et Docker Compose
- Un bot Discord créé dans le [Discord Developer Portal](https://discord.com/developers/applications)
- Une URL de Status Page Uptime Kuma **ou** l'URL de l'API Uptime Kuma avec sa clé API
- L'URL de l'API Raidtech Roadmap et l'URL de base du site Roadmap

## Installation avec Docker Compose

1. Clonez le dépôt, puis placez-vous dans son dossier :

   ```bash
   git clone https://github.com/raidoudou/raidtech-discord-bot.git
   cd raidtech-discord-bot
   ```

2. Créez votre fichier de configuration :

   ```bash
   cp .env.example .env
   ```

3. Modifiez `.env` et renseignez vos propres valeurs. Ne publiez jamais ce fichier.

4. Démarrez le bot :

   ```bash
   docker compose up -d --build
   ```

5. Consultez les logs :

   ```bash
   docker compose logs -f
   ```

## Configuration

Toutes les variables sont documentées dans `.env.example`.

| Variable | Obligatoire | Description |
|---|---:|---|
| `DISCORD_BOT_TOKEN` | Oui | Token privé du bot Discord |
| `ROADMAP_API_URL` | Oui | URL de l'endpoint API qui retourne les événements de la roadmap |
| `ROADMAP_BASE_URL` | Oui | URL de base du site web de la roadmap |
| `KUMA_STATUSPAGE_URL` | Selon le mode | URL publique de la Status Page Uptime Kuma |
| `KUMA_API_URL` | Selon le mode | URL de l'API Uptime Kuma, si le mode API authentifié est utilisé |
| `KUMA_API_KEY` | Selon le mode | Clé API Uptime Kuma, requise avec `KUMA_API_URL` |
| `KUMA_DISCORD_CHANNEL_ID` | Non | Salon Discord du tableau de bord Kuma |
| `ROADMAP_DISCORD_CHANNEL_ID` | Non | Salon Discord des notifications Roadmap |
| `KUMA_BUTTON_URL` | Non | URL cible du bouton du tableau de bord Kuma |
| `KUMA_REFRESH_INTERVAL` | Non | Intervalle de rafraîchissement Kuma, en secondes |
| `ROADMAP_POLL_SECONDS` | Non | Intervalle de vérification de la Roadmap, en secondes |
| `TZ` | Non | Fuseau horaire, par défaut `Europe/Paris` |

Pour Uptime Kuma, configurez `KUMA_STATUSPAGE_URL`, ou configurez **les deux** variables `KUMA_API_URL` et `KUMA_API_KEY`.

Les identifiants de salons ont des valeurs par défaut dans `config.py`. Il est recommandé de définir les vôtres dans `.env`.

## Données persistantes

Docker Compose monte les dossiers suivants :

- `./data/uptime_kuma` : état du tableau de bord et ressources de marque téléchargées.
- `./data/roadmap` : base SQLite du suivi des releases.

Ces dossiers sont créés localement au démarrage et ne doivent pas être versionnés.

## Développement et tests

Installer les dépendances Python :

```bash
pip install -r requirements.txt
```

Le module Roadmap utilise Playwright avec Chromium. L'image Docker installe automatiquement Chromium et ses dépendances système.

Lancer les tests disponibles :

```bash
python -m unittest test_roadmap.py
```

## Licence et attribution

Le fichier `LICENSE-KUMACORD` conserve la licence et l'attribution du code provenant du projet KumaCord. Il ne constitue pas une licence globale pour l'ensemble des fichiers de ce dépôt. Les conditions de réutilisation des autres composants doivent être définies séparément par leurs auteurs.
