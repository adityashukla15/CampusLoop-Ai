import { randomBytes, randomUUID } from 'node:crypto'
import { createServer } from 'node:net'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const frontendRoot = resolve(fileURLToPath(new URL('..', import.meta.url)))
const backendScript = resolve(
  frontendRoot,
  '..',
  'backend',
  'tests',
  'provision_playwright_e2e.py',
)
const playwrightCli = resolve(
  frontendRoot,
  'node_modules',
  '@playwright',
  'test',
  'cli.js',
)
const adminDatabaseUrl = process.env.CAMPUS_E2E_ADMIN_DATABASE_URL
const runId = randomUUID().replaceAll('-', '')
const accountRoles = ['admin', 'faculty', 'staff', 'student']
const generatedEnv = {
  CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE: '1',
  CAMPUS_E2E_RUN_ID: runId,
  APP_ENV: 'testing',
  APP_COMPONENT: 'api',
  MIGRATION_MODE: 'postgres',
  AUTH_V2_ENABLED: 'true',
  FIREBASE_COMPATIBILITY_ROUTES_ENABLED: 'false',
  USE_FIREBASE_EMULATORS: 'false',
  WEB_PUSH_ENABLED: 'false',
  FCM_ENABLED: 'false',
}

for (const name of [
  'AUTH_V2_ACCESS_TOKEN_SECRET',
  'AUTH_V2_REFRESH_TOKEN_SECRET',
  'AUTH_V2_PASSWORD_RESET_SECRET',
]) {
  generatedEnv[name] = randomBytes(48).toString('base64url')
}

for (const role of accountRoles) {
  const prefix = `CAMPUS_E2E_${role.toUpperCase()}`
  generatedEnv[`${prefix}_EMAIL`] = `${role}-${runId}@example.com`
  generatedEnv[`${prefix}_PASSWORD`] = randomBytes(32).toString('base64url')
}

function run(command, args, env, cwd, inheritOutput = false) {
  return spawnSync(command, args, {
    cwd,
    env,
    encoding: 'utf8',
    stdio: inheritOutput ? 'inherit' : 'pipe',
    windowsHide: true,
  })
}

function availablePort() {
  return new Promise((resolvePort, reject) => {
    const server = createServer()
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address()
      server.close((error) => (error ? reject(error) : resolvePort(port)))
    })
  })
}

function parseSafeResult(stdout) {
  try {
    return JSON.parse(stdout.trim())
  } catch {
    return null
  }
}

async function main() {
  if (
    process.env.CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE !== '1'
    || !adminDatabaseUrl
  ) {
    console.error(
      'E2E setup refused: set CAMPUS_E2E_ALLOW_DISPOSABLE_DATABASE=1 and a loopback CAMPUS_E2E_ADMIN_DATABASE_URL.',
    )
    process.exitCode = 1
    return
  }

  let workdir
  let setupEnv
  let provisioned = false
  let resultCode = 1
  try {
    workdir = mkdtempSync(join(tmpdir(), 'campusloop-playwright-e2e-'))
    const apiPort = await availablePort()
    const frontendPort = await availablePort()
    const targetDatabaseUrl = new URL(adminDatabaseUrl)
    const databaseName = `campusloop_e2e_${runId}`
    targetDatabaseUrl.pathname = `/${databaseName}`
    generatedEnv.CAMPUS_E2E_WORKDIR = workdir
    generatedEnv.CAMPUS_E2E_DATABASE_URL = targetDatabaseUrl.toString()
    generatedEnv.DATABASE_URL = targetDatabaseUrl.toString()
    generatedEnv.TEST_DATABASE_URL = targetDatabaseUrl.toString()
    generatedEnv.CAMPUS_E2E_API_PORT = String(apiPort)
    generatedEnv.CAMPUS_E2E_FRONTEND_PORT = String(frontendPort)
    generatedEnv.CAMPUS_E2E_BASE_URL = `http://127.0.0.1:${frontendPort}`
    generatedEnv.VITE_API_BASE_URL = `http://127.0.0.1:${apiPort}/api/v1`

    setupEnv = {
      ...process.env,
      ...generatedEnv,
      CAMPUS_E2E_ADMIN_DATABASE_URL: adminDatabaseUrl,
    }
    const playwrightEnv = { ...setupEnv }
    delete playwrightEnv.CAMPUS_E2E_ADMIN_DATABASE_URL
    delete playwrightEnv.CAMPUS_E2E_WEB_PUSH
    delete playwrightEnv.VITE_WEB_PUSH_PUBLIC_KEY

    const setup = run(
      process.env.PYTHON || 'python',
      [backendScript, 'provision', runId],
      setupEnv,
      workdir,
    )
    const metadata = parseSafeResult(setup.stdout || '')
    if (setup.status !== 0 || !metadata?.login_verified) {
      console.error(`E2E provisioning failed (${metadata?.error || 'SETUP_FAILED'}).`)
    } else {
      provisioned = true
      const accountIds = accountRoles
        .map((role) => `${role}=${metadata.accounts[role].id}`)
        .join(' ')
      console.log(
        `Provisioned synthetic E2E campus=${metadata.campus_id} accounts: ${accountIds}; Auth-v2 login and role/campus checks passed.`,
      )

      const playwright = run(
        process.execPath,
        [playwrightCli, 'test', '--config=playwright.config.js', ...process.argv.slice(2)],
        playwrightEnv,
        frontendRoot,
        true,
      )
      resultCode = playwright.status ?? 1
    }
  } catch {
    console.error('E2E runner failed without exposing runtime credentials.')
    resultCode = 1
  } finally {
    if (provisioned && setupEnv) {
      const cleanup = run(
        process.env.PYTHON || 'python',
        [backendScript, 'cleanup', runId],
        setupEnv,
        workdir,
      )
      const cleanupResult = parseSafeResult(cleanup.stdout || '')
      if (cleanup.status !== 0 || cleanupResult?.dropped !== true) {
        console.error(
          `E2E cleanup failed (${cleanupResult?.error || 'CLEANUP_FAILED'}); the run database was not confirmed removed.`,
        )
        resultCode = 1
      } else {
        console.log('Removed the uniquely marked E2E database created for this run.')
      }
    }
    if (workdir) rmSync(workdir, { recursive: true, force: true })
  }

  process.exitCode = resultCode
}

await main()
