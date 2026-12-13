# Lokale planning voor synthetische QA

Gebruik Python 3.11+ en IANA-tijdzones. De wachtrij is single-host en verwerkt alleen synthetische opdrachten. De planner gebruikt Europe/Amsterdam: 15m elk kwartier, daily 07.00, weekly maandag 08.00, monthly dag 1 om 09.00. Post-change vereist dezelfde UUID bij herhaalde meldingen. Gebruik een tijdelijk SQLite-pad voor de tests. Een crash kan een job in running achterlaten. Onzekere uitkomsten mogen nooit blind herhaald worden. Een callback moet pas na bewijs van uitvoering exact True teruggeven. Permanente verwerking en n8n zijn niet vrijgegeven.
