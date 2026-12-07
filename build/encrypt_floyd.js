#!/usr/bin/env node
// floyd-plain.json -> floyd-data.enc.js (AES-256-GCM, PBKDF2-SHA256). Passwort: FLOYD_PASSWORD (nicht im Repo).
const fs = require('fs'), crypto = require('crypto'), path = require('path');
const pw = process.env.FLOYD_PASSWORD; if (!pw) throw new Error('FLOYD_PASSWORD fehlt');
const plain = fs.readFileSync(path.join(__dirname, 'floyd-plain.json'), 'utf8');
const salt = crypto.randomBytes(16), iv = crypto.randomBytes(12), IT = 250000;
const key = crypto.pbkdf2Sync(pw, salt, IT, 32, 'sha256');
const c = crypto.createCipheriv('aes-256-gcm', key, iv);
const ct = Buffer.concat([c.update(plain, 'utf8'), c.final(), c.getAuthTag()]);
fs.writeFileSync(path.join(__dirname, '..', 'floyd-data.enc.js'), 'window.FLOYD_ENC = ' + JSON.stringify({v:1,iterations:IT,hash:'SHA-256',salt:salt.toString('base64'),iv:iv.toString('base64'),ct:ct.toString('base64')}) + ';\n');
console.log('OK floyd-data.enc.js (' + ct.length + ' bytes)');
