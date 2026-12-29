# HA Jauge NRF

<p align="center">
  <img src="custom_components/jauge_nrf/brand/icon@2x.png" width="128" alt="Jauge NRF icon">
</p>

Intégration personnalisée **Home Assistant** pour piloter des jauges analogiques à servomoteur **Jauge NRF** (nRF52840 Zigbee 3.0 Sleepy End Device via Zigbee2MQTT).

## Fonctionnalités

- **Sélection directe par appareil (`DeviceSelector`)** : choisissez le capteur source (ex. `sensor.frient_linky_power`) puis directement l'appareil `Jauge_NRF_v1` — les entités `servo_position`, `ldr`, `battery` et `voltage` sont détectées automatiquement.
- **Table de correspondance `valeur:angle`** avec interpolation linéaire (ex. `0:180, 500:145, 1500:105, 3000:65, 6000:0`).
- **Seuil mort configurable (`°`)** pour éviter les micro-mouvements inutiles et préserver la pile.
- **Mode nuit automatique (LDR)** : met en pause l'envoi des ordres servo sous le seuil configuré et expose un capteur de warning `Mode nuit (en pause)`. Dès que la lumière revient (réveil instantané `LPCOMP` sur le nRF52840), l'intégration renvoie immédiatement l'angle à jour.
- **Projection d'autonomie de la pile (`Autonomie estimée`, en jours)** :
  - Comptage réel persistant des mouvements de servo (`.storage/jauge_nrf.*`) avec modèle adaptatif `espjaugeIDF`.
  - Historique de baisse réelle du pourcentage batterie sur 30 jours.
  - Estimation **physique** au démarrage puis **hybride** (`60 %` historique réel + `40 %` modèle physique).

## Installation

### Manuelle
1. Copier `custom_components/jauge_nrf/` dans `/config/custom_components/jauge_nrf/`.
2. Redémarrer Home Assistant.
3. Aller dans **Paramètres → Appareils et services → + Ajouter une intégration → Jauge NRF**.

### HACS (dépôt personnalisé)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=maximeblanchard&repository=ha-jauge-nrf&category=integration)

Ou manuellement : ajouter `https://github.com/maximeblanchard/ha-jauge-nrf` comme dépôt personnalisé de type **Intégration**.

## Entités créées

| Entité | Description |
| :--- | :--- |
| `sensor.<nom>_angle_cible` | Angle calculé (`°`) avec attributs `mode_nuit`, `last_sent_angle`, `source_value`, `ldr`, entités détectées |
| `sensor.<nom>_autonomie_estimee` | Projection d'autonomie (`j`) avec `methode`, `mouvements_24h`, conso veille/servo (`mAh/j`), `baisse_pct_jour` |
| `binary_sensor.<nom>_mode_nuit` | Warning actif quand `ldr < seuil` (mouvements servo en pause) |
| `switch.<nom>_suivi_actif` | Active/met en pause le suivi de la jauge |
| `button.<nom>_forcer_synchro` | Force l'envoi immédiat de l'angle cible |

## Matériel & Firmware associé
- Firmware nRF52840 Zigbee 3.0 (nRF Connect SDK v2.9.1) + convertisseur Zigbee2MQTT (`jauge_nrf.mjs`) dans le dépôt `arduino/jauge_nrf_zigbee`.
