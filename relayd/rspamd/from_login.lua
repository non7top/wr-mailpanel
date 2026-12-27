local M = {}

local function lower(s)
  return s and string.lower(s) or nil
end

-- Returns nil when the From header matches the login, otherwise a reject reason.
function M.check(user, from_list)
  if not user or user == '' then
    return nil
  end
  if not from_list or #from_list == 0 then
    return 'missing From header'
  end
  for _, from in ipairs(from_list) do
    if lower(from.addr) ~= lower(user) then
      return 'From header does not match login'
    end
  end
  return nil
end

if rspamd_config then
  rspamd_config:register_symbol({
    name = 'FROM_LOGIN_MISMATCH',
    type = 'prefilter',
    priority = 10,
    callback = function(task)
      local reason = M.check(task:get_user(), task:get_from('mime'))
      if reason then
        task:set_pre_result('reject', reason)
      end
    end,
  })
end

return M
