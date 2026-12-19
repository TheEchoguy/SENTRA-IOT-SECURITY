/**
 * JSON Schema validators compiled once from /contracts via Ajv (Draft 2020-12).
 */

import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const contractsDir = join(__dirname, "../../contracts");

const envelopeSchema = JSON.parse(readFileSync(join(contractsDir, "envelope.schema.json"), "utf8"));
const commandSchema = JSON.parse(readFileSync(join(contractsDir, "command.schema.json"), "utf8"));

const ajv = new Ajv2020({ allErrors: true, strict: false });
addFormats(ajv);

export const validateEnvelope = ajv.compile(envelopeSchema);
export const validateCommand = ajv.compile(commandSchema);
