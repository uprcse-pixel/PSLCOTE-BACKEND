from fastapi import FastAPI, APIRouter, HTTPException
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, EmailStr
from typing import List, Optional
import uuid
from datetime import datetime, timezone
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Create the main app without a prefix
app = FastAPI()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")


# Define Models
class ContactForm(BaseModel):
    model_config = ConfigDict(extra="ignore")
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    company: str
    email: EmailStr
    phone: str
    requirement: str
    file_url: Optional[str] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ContactFormCreate(BaseModel):
    name: str
    company: str
    email: EmailStr
    phone: str
    requirement: str
    file_url: Optional[str] = None


# Add your routes to the router
@api_router.get("/")
async def root():
    return {"message": "PSLCOTE API"}

async def send_email_notification(contact_data: dict):
    """Send email notification when contact form is submitted"""
    try:
        # Get email configuration from environment
        smtp_host = os.environ.get('SMTP_HOST', 'smtp.gmail.com')
        smtp_port = int(os.environ.get('SMTP_PORT', '587'))
        smtp_user = os.environ.get('SMTP_USER')
        smtp_password = os.environ.get('SMTP_PASSWORD')
        email_from = os.environ.get('EMAIL_FROM')
        email_to = os.environ.get('EMAIL_TO')
        
        if not all([smtp_user, smtp_password, email_from, email_to]):
            logger.warning("Email configuration incomplete, skipping email notification")
            return
        
        # Create email message
        msg = MIMEMultipart('alternative')
        msg['Subject'] = f"New Contact Form Submission from {contact_data['company']}"
        msg['From'] = email_from
        msg['To'] = email_to
        msg['Reply-To'] = contact_data['email']  # Customer's email for easy reply
        
        # Create HTML email body
        html_body = f"""
        <html>
            <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
                <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #ddd; border-radius: 8px;">
                    <h2 style="color: #0066cc; border-bottom: 2px solid #0066cc; padding-bottom: 10px;">
                        New Contact Form Submission
                    </h2>
                    
                    <div style="margin: 20px 0;">
                        <p style="margin: 10px 0;"><strong>Name:</strong> {contact_data['name']}</p>
                        <p style="margin: 10px 0;"><strong>Company:</strong> {contact_data['company']}</p>
                        <p style="margin: 10px 0;"><strong>Email:</strong> <a href="mailto:{contact_data['email']}">{contact_data['email']}</a></p>
                        <p style="margin: 10px 0;"><strong>Phone:</strong> <a href="tel:{contact_data['phone']}">{contact_data['phone']}</a></p>
                    </div>
                    
                    <div style="background-color: #f5f5f5; padding: 15px; border-radius: 5px; margin: 20px 0;">
                        <h3 style="color: #0066cc; margin-top: 0;">Requirements:</h3>
                        <p style="white-space: pre-wrap;">{contact_data['requirement']}</p>
                    </div>
                    
                    <div style="margin-top: 20px; padding-top: 20px; border-top: 1px solid #ddd; font-size: 12px; color: #666;">
                        <p>Submitted on: {contact_data.get('timestamp', 'N/A')}</p>
                        <p>You can reply directly to this email to respond to the customer.</p>
                    </div>
                </div>
            </body>
        </html>
        """
        
        # Create plain text version as fallback
        text_body = f"""
        New Contact Form Submission from PSLCOTE Website
        
        Name: {contact_data['name']}
        Company: {contact_data['company']}
        Email: {contact_data['email']}
        Phone: {contact_data['phone']}
        
        Requirements:
        {contact_data['requirement']}
        
        Submitted on: {contact_data.get('timestamp', 'N/A')}
        """
        
        # Attach both HTML and plain text versions
        part1 = MIMEText(text_body, 'plain')
        part2 = MIMEText(html_body, 'html')
        msg.attach(part1)
        msg.attach(part2)
        
        # Send email
        with smtplib.SMTP(smtp_host, smtp_port) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
        
        logger.info(f"Email notification sent successfully to {email_to}")
        
    except Exception as e:
        logger.error(f"Failed to send email notification: {str(e)}")
        # Don't raise exception - we don't want email failure to block form submission


@api_router.post("/contact", response_model=ContactForm)
async def create_contact(input: ContactFormCreate):
    contact_dict = input.model_dump()
    contact_obj = ContactForm(**contact_dict)
    
    # Convert to dict and serialize datetime to ISO string for MongoDB
    doc = contact_obj.model_dump()
    doc['timestamp'] = doc['timestamp'].isoformat()
    
    # Save to database
    _ = await db.contact_forms.insert_one(doc)
    
    # Send email notification (non-blocking)
    try:
        await send_email_notification(doc)
    except Exception as e:
        logger.error(f"Email notification failed but form saved: {str(e)}")
    
    return contact_obj

@api_router.get("/contacts", response_model=List[ContactForm])
async def get_contacts(skip: int = 0, limit: int = 50):
    # Add index for optimized queries
    await db.contact_forms.create_index([('timestamp', -1)])
    
    contacts = await db.contact_forms.find({}, {"_id": 0}).sort('timestamp', -1).skip(skip).limit(limit).to_list(limit)
    
    for contact in contacts:
        if isinstance(contact['timestamp'], str):
            contact['timestamp'] = datetime.fromisoformat(contact['timestamp'])
    
    return contacts

# Include the router in the main app
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()