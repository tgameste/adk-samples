var body = JSON.parse(context.getVariable('request.content') || '{}');

var rawMessage = body.message;
var userId     = body.user_id    || 'anonymous';
var sessionId  = body.session_id || null;
var runConfig  = body.run_config || null;

// Normalize message: accept plain string or Content object {role, parts:[{text}]}
var message;
if (typeof rawMessage === 'string') {
  message = { role: 'user', parts: [{ text: rawMessage }] };
} else if (rawMessage && typeof rawMessage === 'object') {
  message = rawMessage;
} else {
  message = { role: 'user', parts: [{ text: '' }] };
}

var innerPayload = { message: message, user_id: userId };
if (sessionId) innerPayload.session_id = sessionId;
if (runConfig)  innerPayload.run_config = runConfig;

var outerPayload = {
  class_method: 'streaming_agent_run_with_events',
  input: { request_json: JSON.stringify(innerPayload) }
};

context.setVariable('re.payload', JSON.stringify(outerPayload));
