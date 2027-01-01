-- What only OpenDocument files need: the document that backend/odt has read, with its formulas and sources.
local C = ...

local function load(name) local f = assert(io.open(name, 'rb')); local s = f:read('a'); f:close(); return s end

-- Rows without brackets are right for Pandoc only when they are the whole formula. See formulas.lua.
local function matrices(tex)
  tex = tex:gsub('\\begin{array}{%w*}', '\\begin{matrix}'):gsub('\\end{array}', '\\end{matrix}')
  local whole = tex:match('^%s*\\begin{matrix}(.*)\\end{matrix}%s*$')
  if whole and not whole:find('&', 1, true) and not whole:find('\\begin', 1, true) then return tex end
  tex = tex:gsub('\\left%s*\\{%s*\\begin{matrix}(.-)\\end{matrix}%s*\\right%s*%.', function(rows)
    if rows:find('\\begin', 1, true) then return end
    if not rows:find('&', 1, true) then rows = rows:gsub('\\\\', ' & \\\\') .. ' &' end  -- with one column the brace would not grow
    return '\\begin{cases}' .. rows .. '\\end{cases}'
  end)
  return (tex:gsub('\\begin{matrix}', '\\text{' .. C.input.key .. 'm}\\begin{pmatrix}'):gsub('\\end{matrix}', '\\end{pmatrix}'))
end

-- Pandoc reads MathML only inside HTML. What it cannot read comes back without a formula.
local function formulas(list)
  local html, tex = {}, {}
  for k, m in ipairs(list) do html[k] = '<p>x' .. m[1] .. '</p>' end
  for k, b in ipairs(pandoc.read(table.concat(html, '\n'), 'html', {}, {}).blocks) do
    b:walk{Math = function(m) tex[k] = matrices(m.text) end}
  end
  return tex
end

-- CSL data by program and version: one value that Pandoc does not know must not cost the document.
local function sources(list)
  local out = pandoc.List{}
  local function read(r) return pandoc.read(pandoc.json.encode{r}, 'csljson', {}, {}).meta.references[1] end
  for _, r in ipairs(list) do
    local ok, ref = pcall(read, r)
    if not ok or not ref then
      C.issue('source_reduced')
      ref = read{id = r.id, type = 'document', title = type(r.title) == 'string' and r.title or r.id}
    end
    out[#out + 1] = ref
  end
  return out
end

local function open()
  local about = pandoc.json.decode(load('about.json'), false)
  local version = tostring(PANDOC_API_VERSION):gsub('%.', ',')
  local doc = pandoc.read('{"pandoc-api-version":[' .. version .. '],' .. load('document.json'):sub(2), 'json', {}, {})
  for code, n in pairs(about.issues) do C.issue(code, n) end
  if about.lang ~= '' then C.input.lang = about.lang end
  if #about.math > 0 then
    local tex = formulas(about.math)
    doc = doc:walk{Math = function(m)
      local k = tonumber(m.text)
      if tex[k] then m.text = tex[k]; return m end
      C.issue('formula')
      return pandoc.Code(about.math[k][2])
    end}
  end
  if #about.references > 0 then
    doc.meta.references = sources(about.references)
  end
  return doc
end

return {open = open}
