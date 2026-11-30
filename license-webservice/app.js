const editor = document.getElementById('licenseText')
const saveButton = document.getElementById('saveButton')
const decodeButton = document.getElementById('decodeButton')
const encodeButton = document.getElementById('encodeButton')
const fileState = document.getElementById('fileState')
const resultOutput = document.getElementById('resultOutput')
const activityIndicator = document.getElementById('activityIndicator')

let savedContent = ''
let busy = false

function setBusy (value) {
  busy = value
  for (const button of [saveButton, decodeButton, encodeButton]) {
    button.disabled = value || !editor.value
  }
  editor.disabled = value
  activityIndicator.classList.toggle('is-busy', value)
}

function updateFileState () {
  const dirty = editor.value !== savedContent
  fileState.textContent = dirty ? 'Unsaved changes' : 'All changes saved'
  fileState.classList.toggle('is-dirty', dirty)
  saveButton.disabled = busy || !dirty
  decodeButton.disabled = busy || !editor.value
  encodeButton.disabled = busy || !editor.value
}

async function requestJson (url, options) {
  const response = await fetch(url, options)
  const payload = await response.json()
  if (!response.ok) {
    throw new Error(payload.error || `Request failed (${response.status})`)
  }
  return payload
}

async function saveFile () {
  if (busy) return
  setBusy(true)
  resultOutput.textContent = 'Saving license file…'
  try {
    await requestJson('/api/license', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content: editor.value })
    })
    savedContent = editor.value
    resultOutput.textContent = 'Saved ms_license.mlc.txt.'
  } catch (error) {
    resultOutput.textContent = `Save failed: ${error.message}`
  } finally {
    setBusy(false)
    updateFileState()
  }
}

async function runAction (action) {
  if (busy) return
  setBusy(true)
  resultOutput.textContent = `Saving changes and running ${action.toUpperCase()}…`
  try {
    await requestJson('/api/license', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content: editor.value })
    })
    savedContent = editor.value
    updateFileState()
    const result = await requestJson('/api/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action })
    })
    resultOutput.textContent = result.output
  } catch (error) {
    resultOutput.textContent = `${action.toUpperCase()} failed: ${error.message}`
  } finally {
    setBusy(false)
    updateFileState()
  }
}

editor.addEventListener('input', updateFileState)
saveButton.addEventListener('click', saveFile)
decodeButton.addEventListener('click', () => runAction('decode'))
encodeButton.addEventListener('click', () => runAction('encode'))
document.addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    saveFile()
  }
})

requestJson('/api/license')
  .then(file => {
    document.getElementById('filename').textContent = file.file
    editor.value = file.content
    savedContent = file.content
    editor.disabled = false
    updateFileState()
    resultOutput.textContent = 'File opened. Edit the license, then save or run an operation.'
  })
  .catch(error => {
    fileState.textContent = 'Unable to open file'
    fileState.classList.add('is-dirty')
    resultOutput.textContent = `Could not load ms_license.mlc.txt: ${error.message}`
  })
