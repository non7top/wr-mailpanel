package.path = 'relayd/rspamd/?.lua;' .. package.path
local rule = require('from_login')

local function expect(name, got, want)
  if got ~= want then
    io.stderr:write(string.format('FAIL %s: got %s want %s\n', name, tostring(got), tostring(want)))
    os.exit(1)
  end
end

expect('match', rule.check('a@x.test', {{addr = 'a@x.test'}}), nil)
expect('case', rule.check('A@X.test', {{addr = 'a@x.TEST'}}), nil)
expect('other address', rule.check('a@x.test', {{addr = 'b@x.test'}}), 'From header does not match login')
expect('two addresses one wrong', rule.check('a@x.test', {{addr = 'a@x.test'}, {addr = 'b@x.test'}}), 'From header does not match login')
expect('missing header', rule.check('a@x.test', {}), 'missing From header')
expect('nil header', rule.check('a@x.test', nil), 'missing From header')
expect('unauthenticated mail untouched', rule.check(nil, {{addr = 'b@x.test'}}), nil)
expect('empty user untouched', rule.check('', {{addr = 'b@x.test'}}), nil)
print('lua ok')
